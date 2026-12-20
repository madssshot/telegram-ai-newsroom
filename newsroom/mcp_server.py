"""MCP server: run your channel from Claude, Cursor or any MCP client.

Start with ``newsroom mcp --config config.yaml``. It shares the SQLite database with the running bot.
"""

from __future__ import annotations

import contextlib

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from .config import Config
from .formatting import build_post
from .llm import LLM
from .pipeline import Newsroom
from .publisher import TelegramPublisher
from .sources import active_sources
from .storage import Item, Storage


def _item_dict(item: Item) -> dict:
    return {
        "id": item.id, "source": item.source, "title": item.title, "link": item.link, "summary": item.summary,
        "score": item.score, "topic": item.topic, "gist": item.gist, "breaking": item.breaking, "status": item.status,
    }


def build_server(config: Config):
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:
        try:  # mcp 1.x
            from mcp.server.fastmcp import FastMCP as Server
        except ImportError as exc:  # pragma: no cover
            raise SystemExit("MCP support is optional: pip install 'telegram-ai-newsroom[mcp]'") from exc

    storage = Storage(config.database)
    mcp = Server("telegram-ai-newsroom")

    @contextlib.asynccontextmanager
    async def newsroom():
        bot = Bot(config.telegram.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        try:
            yield Newsroom(config, storage, LLM(config.llm), TelegramPublisher(bot, config.telegram.channel))
        finally:
            await bot.session.close()

    @mcp.tool()
    def status() -> dict:
        """Newsroom statistics for the last 24 hours, autopilot state and number of sources."""
        s = storage.stats()
        s["paused"] = storage.get("paused") == "1"
        autopilot = storage.get("autopilot")
        s["autopilot"] = config.autopilot.enabled if autopilot == "" else autopilot == "1"
        s["sources"] = len(active_sources(config, storage))
        s["channel"] = config.telegram.channel
        return s

    @mcp.tool()
    def list_candidates(limit: int = 10, min_score: int = 1) -> list[dict]:
        """Best unpublished stories, highest score first. Score is 0-3 as judged by the AI editor."""
        return [_item_dict(i) for i in storage.items(("scored", "carded"), limit=limit, min_score=min_score)]

    @mcp.tool()
    def search_news(query: str, limit: int = 20) -> list[dict]:
        """Search collected news by a word in the title or summary."""
        return [_item_dict(i) for i in storage.search(query, limit)]

    @mcp.tool()
    async def collect_now() -> dict:
        """Fetch all sources and score new items right now (normally runs on a schedule)."""
        async with newsroom() as room:
            new = await room.collect()
            candidates = await room.triage()
        return {"new_items": new, "candidates": candidates}

    @mcp.tool()
    async def draft_post(item_id: int) -> dict:
        """Write a post for a story without publishing it. Returns the draft id and its Telegram HTML."""
        async with newsroom() as room:
            draft_id = await room.make_draft(item_id)
        d = storage.get_draft(draft_id)
        return {"draft_id": draft_id, "html": d.text, "image": d.image, "poll": d.poll}

    @mcp.tool()
    async def publish_draft(draft_id: int) -> dict:
        """Publish a draft created by draft_post to the channel."""
        async with newsroom() as room:
            message_id = await room.publish_draft(draft_id)
        return {"published": True, "message_id": message_id}

    @mcp.tool()
    async def publish_custom(title: str, body: str, image_url: str = "") -> dict:
        """Publish your own post. Body is plain text; **bold** and lines starting with • are supported."""
        text = build_post(title, body, signature=config.channel.signature)
        async with newsroom() as room:
            draft_id = storage.add_draft(None, text, image_url or None, None)
            message_id = await room.publish_draft(draft_id)
        return {"published": True, "message_id": message_id}

    @mcp.tool()
    def skip_story(item_id: int) -> str:
        """Mark a story as skipped so it is not suggested again."""
        storage.update_item(item_id, status="skipped")
        return "skipped"

    @mcp.tool()
    def list_sources() -> list[dict]:
        """All active RSS sources."""
        return [{"name": s.name, "url": s.url, "weight": s.weight} for s in active_sources(config, storage)]

    @mcp.tool()
    def add_source(name: str, url: str, weight: float = 1.0) -> str:
        """Add an RSS/Atom feed. Weight above 1 boosts its stories, below 1 lowers them."""
        storage.add_source(name, url, weight)
        return f"added {name}"

    @mcp.tool()
    def remove_source(name: str) -> str:
        """Disable a source by name."""
        storage.remove_source(name)
        return f"disabled {name}"

    @mcp.tool()
    def set_autopilot(enabled: bool) -> str:
        """Turn automatic publishing on or off."""
        storage.set("autopilot", "1" if enabled else "0")
        return f"autopilot {'on' if enabled else 'off'}"

    return mcp


def run_mcp(config: Config) -> None:
    build_server(config).run()
