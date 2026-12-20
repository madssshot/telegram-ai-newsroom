"""Fetching RSS/Atom feeds and turning entries into items."""

from __future__ import annotations

import asyncio
import calendar
import html
import logging
import re

import feedparser
import httpx
from bs4 import BeautifulSoup

from .config import Config, Source
from .storage import Item, Storage

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; telegram-ai-newsroom/0.1; +https://github.com/madssshot/telegram-ai-newsroom)"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def clean_text(text: str, limit: int = 600) -> str:
    text = html.unescape(_TAG_RE.sub(" ", text or ""))
    text = _WS_RE.sub(" ", text).strip()
    return text[:limit]


def active_sources(config: Config, storage: Storage) -> list[Source]:
    """Sources from the config merged with ones added or disabled at runtime (via the bot or MCP)."""
    overrides = storage.source_overrides()
    result = []
    for s in config.sources:
        row = overrides.get(s.name)
        if row is not None and not row["enabled"]:
            continue
        result.append(s)
    known = {s.name for s in config.sources}
    for name, row in overrides.items():
        if name not in known and row["enabled"] and row["url"]:
            result.append(Source(name=name, url=row["url"], weight=row["weight"]))
    return result


def entry_image(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            url = media.get("url")
            if url and (media.get("medium") in (None, "image") or key == "media_thumbnail"):
                return url
    for enc in entry.get("enclosures") or []:
        if str(enc.get("type", "")).startswith("image") and enc.get("href"):
            return enc["href"]
    raw = entry.get("summary") or ""
    match = re.search(r'<img[^>]+src="([^"]+)"', raw)
    return match.group(1) if match else None


def entry_time(entry) -> float | None:
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            return float(calendar.timegm(parsed))
    return None


def parse_feed(source: Source, content: bytes | str) -> list[Item]:
    feed = feedparser.parse(content)
    items = []
    for e in feed.entries:
        title = clean_text(e.get("title", ""), 300)
        link = e.get("link") or ""
        if not title or not link:
            continue
        items.append(Item(
            source=source.name,
            title=title,
            link=link,
            summary=clean_text(e.get("summary") or e.get("description") or ""),
            image=entry_image(e),
            published_at=entry_time(e),
        ))
    return items


async def fetch_source(http: httpx.AsyncClient, source: Source) -> list[Item]:
    try:
        resp = await http.get(source.url, headers=HEADERS, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("source %s failed: %s", source.name, exc)
        return []
    items = parse_feed(source, resp.content)
    log.info("source %s: %d entries", source.name, len(items))
    return items


async def fetch_all(sources: list[Source], timeout: float = 20) -> list[Item]:
    async with httpx.AsyncClient(timeout=timeout) as http:
        batches = await asyncio.gather(*(fetch_source(http, s) for s in sources))
    return [item for batch in batches for item in batch]


async def og_image(url: str, timeout: float = 10) -> str | None:
    """Best image for an article page (og:image / twitter:image), used when the feed has none."""
    try:
        async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}) as http:
            resp = await http.get(url, follow_redirects=True)
            resp.raise_for_status()
    except httpx.HTTPError:
        return None
    soup = BeautifulSoup(resp.text[:300_000], "html.parser")
    for attr, name in (("property", "og:image"), ("name", "twitter:image"), ("property", "og:image:url")):
        tag = soup.find("meta", attrs={attr: name})
        if tag and tag.get("content", "").startswith("http"):
            return tag["content"]
    return None
