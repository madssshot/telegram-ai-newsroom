"""The AI part: scoring items in batches and writing posts."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import ChannelProfile, Source
from .formatting import build_post
from .llm import JSONModel, LLMError
from .prompts import triage_input, triage_prompt, writer_input, writer_prompt
from .storage import Item

log = logging.getLogger(__name__)


@dataclass
class Verdict:
    score: int
    topic: str = ""
    dup: bool = False
    breaking: bool = False
    gist: str = ""


@dataclass
class Post:
    html: str
    poll: dict | None = None
    title: str = ""


def _clamp(value, lo: int = 0, hi: int = 3) -> int:
    try:
        return max(lo, min(hi, int(round(float(value)))))
    except (TypeError, ValueError):
        return 0


def _clean_poll(poll) -> dict | None:
    if not isinstance(poll, dict):
        return None
    question = str(poll.get("q") or poll.get("question") or "").strip()[:255]
    options = [str(o).strip()[:100] for o in poll.get("options") or [] if str(o).strip()][:10]
    if not question or len(options) < 2:
        return None
    return {"q": question, "options": options}


class Editor:
    def __init__(self, llm: JSONModel, channel: ChannelProfile, weights: dict[str, float] | None = None):
        self.llm = llm
        self.channel = channel
        self.weights = weights or {}

    @classmethod
    def for_sources(cls, llm: JSONModel, channel: ChannelProfile, sources: list[Source]) -> Editor:
        return cls(llm, channel, {s.name: s.weight for s in sources})

    async def triage(self, items: list[Item], recent_titles: list[str]) -> dict[int, Verdict]:
        """Score a batch. Keys are positions in ``items``. Raises LLMError if the model fails."""
        if not items:
            return {}
        numbered = [f"{i + 1}. [{it.source}] {it.title} - {it.summary[:220]}" for i, it in enumerate(items)]
        data = await self.llm.complete_json(triage_prompt(self.channel), triage_input(recent_titles, numbered))
        verdicts: dict[int, Verdict] = {}
        for entry in data.get("items") or []:
            if not isinstance(entry, dict):
                continue
            idx = _clamp(entry.get("id"), 1, len(items)) - 1
            if idx in verdicts:
                continue
            item = items[idx]
            weight = self.weights.get(item.source, 1.0)
            verdicts[idx] = Verdict(
                score=_clamp(_clamp(entry.get("s", entry.get("score"))) * weight),
                topic=str(entry.get("topic") or "")[:30],
                dup=bool(entry.get("dup")),
                breaking=bool(entry.get("breaking")),
                gist=str(entry.get("gist") or "")[:200],
            )
        missing = len(items) - len(verdicts)
        if missing:
            log.warning("triage: model skipped %d of %d items", missing, len(items))
        return verdicts

    async def write(self, item: Item, signature: str = "") -> Post:
        data = await self.llm.complete_json(
            writer_prompt(self.channel), writer_input(item.source, item.title, item.summary, item.link)
        )
        title = str(data.get("title") or "").strip()
        body = str(data.get("body") or "").strip()
        if not title or not body:
            raise LLMError("writer returned an empty title or body")
        post_html = build_post(
            title, body, emoji=str(data.get("emoji") or ""), source=item.source, link=item.link, signature=signature
        )
        poll = _clean_poll(data.get("poll")) if self.channel.polls else None
        return Post(html=post_html, poll=poll, title=title)
