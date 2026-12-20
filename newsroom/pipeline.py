"""The newsroom loop: collect -> filter -> triage -> review cards / breaking alerts / autopilot."""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from .config import Config, in_hours
from .editor import Editor
from .filters import is_duplicate, matches_any, similarity, skip_reason
from .llm import JSONModel, LLMError
from .publisher import Publisher
from .sources import active_sources, fetch_all, og_image
from .storage import Item, Storage

log = logging.getLogger(__name__)
HOUR = 3600
DAY = 86400


class Notifier(Protocol):
    """Where the newsroom talks to its editors. The Telegram bot implements it; tests use a fake."""

    async def send_card(self, item: Item) -> None: ...
    async def send_breaking(self, item: Item, published: bool) -> None: ...
    async def send_draft(self, draft_id: int, text: str, image: str | None, poll: dict | None) -> None: ...


class Newsroom:
    def __init__(self, config: Config, storage: Storage, llm: JSONModel, publisher: Publisher,
                 notifier: Notifier | None = None, fetcher=fetch_all):
        self.config = config
        self.storage = storage
        self.llm = llm
        self.publisher = publisher
        self.notifier = notifier
        self.fetcher = fetcher
        self.tz = ZoneInfo(config.schedule.timezone)

    # ---------- settings that can be flipped at runtime ----------
    @property
    def paused(self) -> bool:
        return self.storage.get("paused") == "1"

    @property
    def autopilot(self) -> bool:
        value = self.storage.get("autopilot")
        return self.config.autopilot.enabled if value == "" else value == "1"

    def editor(self) -> Editor:
        return Editor.for_sources(self.llm, self.config.channel, active_sources(self.config, self.storage))

    # ---------- stages ----------
    async def collect(self) -> int:
        """Fetch every source and store new items. Returns how many fresh items are waiting for triage."""
        sources = active_sources(self.config, self.storage)
        fetched = await self.fetcher(sources)
        fresh = 0
        now = time.time()
        for item in fetched:
            if self.storage.is_known(item.link, item.title):
                continue
            reason = skip_reason(item, self.config.filters, now)
            item.status = {"stale": "stale"}.get(reason, "low") if reason else "new"
            if self.storage.add_item(item) and item.status == "new":
                fresh += 1
        log.info("collect: %d fetched, %d new", len(fetched), fresh)
        return fresh

    def _min_score(self) -> int:
        scores = [self.config.review.min_score]
        if self.autopilot:
            scores.append(self.config.autopilot.min_score)
        return min(scores)

    async def triage(self) -> int:
        """Score waiting items with the LLM. Returns how many became candidates."""
        pending = self.storage.items("new", limit=500)
        pending.sort(key=lambda it: it.created)
        if not pending:
            return 0
        recent = self.storage.recent_titles()
        threshold = self.config.filters.similarity
        candidates = 0
        batch_size = max(1, self.config.schedule.triage_batch)
        editor = self.editor()
        for start in range(0, len(pending), batch_size):
            batch: list[Item] = []
            for item in pending[start:start + batch_size]:
                if is_duplicate(item.title, recent + [b.title for b in batch], threshold):
                    self.storage.update_item(item.id, status="dup")
                else:
                    batch.append(item)
            if not batch:
                continue
            try:
                verdicts = await editor.triage(batch, recent)
                self.storage.log("llm")
            except LLMError as exc:
                log.error("triage failed, items stay queued: %s", exc)
                return candidates
            for idx, item in enumerate(batch):
                v = verdicts.get(idx)
                if v is None:
                    continue  # retried next cycle
                breaking = v.breaking or (
                    self.config.breaking.enabled and matches_any(f"{item.title} {item.summary}", self.config.breaking.keywords)
                )
                if v.dup:
                    status = "dup"
                elif v.score >= self._min_score() or (breaking and v.score >= 1):
                    status = "scored"
                    candidates += 1
                    recent.append(item.title)
                else:
                    status = "low"
                self.storage.update_item(item.id, score=v.score, topic=v.topic, gist=v.gist,
                                         breaking=breaking, status=status)
        log.info("triage: %d candidates", candidates)
        return candidates

    def _sources_reporting(self, item: Item, hours: float = 6) -> int:
        """How many different sources reported roughly the same story recently."""
        since = time.time() - hours * HOUR
        rows = self.storage.db.execute(
            "SELECT source, title FROM items WHERE created>=?", (since,)
        ).fetchall()
        sources = {r["source"] for r in rows if similarity(item.title, r["title"]) >= self.config.filters.similarity}
        return len(sources | {item.source})

    async def route(self) -> None:
        cfg = self.config
        scored = self.storage.items("scored", limit=200)
        # Breaking news first
        if cfg.breaking.enabled:
            fresh_after = time.time() - cfg.breaking.max_age_minutes * 60
            for item in [i for i in scored if i.breaking]:
                if (item.published_at or item.created) < fresh_after:
                    self.storage.update_item(item.id, breaking=False)
                    continue
                published = False
                if (cfg.breaking.auto_publish and self.storage.count("breaking_auto", DAY) < cfg.breaking.max_per_day
                        and self._sources_reporting(item) >= cfg.breaking.min_sources):
                    await self.publish_item(item.id)
                    self.storage.log("breaking_auto")
                    published = True
                else:
                    self.storage.update_item(item.id, status="carded")
                if self.notifier:
                    await self.notifier.send_breaking(self.storage.get_item(item.id), published)
                scored.remove(item)
        # Review cards for editors
        if not (cfg.review.enabled and self.notifier):
            return
        budget = min(cfg.review.max_cards_per_cycle, cfg.review.max_cards_per_hour - self.storage.count("card", HOUR))
        per_source: dict[str, int] = {}
        for item in scored:
            if budget <= 0:
                break
            if item.score < cfg.review.min_score or per_source.get(item.source, 0) >= cfg.review.max_per_source:
                continue
            await self.notifier.send_card(item)
            self.storage.update_item(item.id, status="carded")
            self.storage.log("card")
            per_source[item.source] = per_source.get(item.source, 0) + 1
            budget -= 1

    async def cycle(self) -> None:
        if self.paused:
            log.info("paused, skipping cycle")
            return
        await self.collect()
        await self.triage()
        await self.route()

    # ---------- autopilot ----------
    def autopilot_pick(self) -> Item | None:
        cfg = self.config.autopilot
        since = time.time() - self.config.filters.max_age_hours * HOUR if self.config.filters.max_age_hours else 0
        pool = self.storage.items(("scored", "carded"), limit=50, min_score=cfg.min_score, since=since)
        return pool[0] if pool else None

    async def autopilot_tick(self) -> Item | None:
        cfg = self.config.autopilot
        if self.paused or not self.autopilot:
            return None
        if not in_hours(cfg.hours, datetime.now(self.tz).hour):
            return None
        if self.storage.count("published", DAY) >= cfg.max_per_day:
            return None
        last = float(self.storage.get("autopilot_last", "0") or 0)
        if time.time() - last < cfg.every_minutes * 60 - 30:
            return None
        item = self.autopilot_pick()
        if not item:
            return None
        self.storage.set("autopilot_last", str(time.time()))
        await self.publish_item(item.id)
        return item

    # ---------- actions used by the bot and the MCP server ----------
    async def make_draft(self, item_id: int) -> int:
        item = self.storage.get_item(item_id)
        if not item:
            raise ValueError(f"item {item_id} not found")
        post = await self.editor().write(item, signature=self.config.channel.signature)
        self.storage.log("llm")
        image = item.image or await og_image(item.link)
        return self.storage.add_draft(item.id, post.html, image, post.poll)

    async def publish_draft(self, draft_id: int) -> int | None:
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ValueError(f"draft {draft_id} not found")
        if draft.status == "published":
            raise ValueError(f"draft {draft_id} is already published")
        message_id = await self.publisher.publish(draft.text, draft.image, draft.poll)
        self.storage.set_draft_status(draft_id, "published")
        self.storage.mark_published(draft.item_id, message_id)
        return message_id

    async def publish_item(self, item_id: int) -> int | None:
        item = self.storage.get_item(item_id)
        if item and item.status == "published":
            raise ValueError(f"item {item_id} is already published")
        draft_id = await self.make_draft(item_id)
        return await self.publish_draft(draft_id)

    def skip_item(self, item_id: int) -> None:
        self.storage.update_item(item_id, status="skipped")
