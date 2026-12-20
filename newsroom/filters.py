"""Cheap filters that run before any LLM call: age, unwanted URLs/keywords, near-duplicate titles."""

from __future__ import annotations

import re
import time
import unicodedata

from .config import Filters
from .storage import Item

_WORD_RE = re.compile(r"\w+", re.UNICODE)
_STOP = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was", "with", "at", "by", "from",
    "as", "after", "over", "new", "says", "said", "и", "в", "на", "с", "по", "из", "о", "что", "ir", "kad", "su", "į",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def tokens(text: str) -> set[str]:
    return {w[:6] for w in _WORD_RE.findall(normalize(text)) if len(w) > 2 and w not in _STOP}


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def is_duplicate(title: str, others: list[str], threshold: float) -> bool:
    return any(similarity(title, other) >= threshold for other in others)


def too_old(item: Item, max_age_hours: float, now: float | None = None) -> bool:
    if not item.published_at or max_age_hours <= 0:
        return False
    return (now or time.time()) - item.published_at > max_age_hours * 3600


def skip_reason(item: Item, filters: Filters, now: float | None = None) -> str | None:
    """Why the item should be dropped without asking the LLM, or None to keep it."""
    if too_old(item, filters.max_age_hours, now):
        return "stale"
    link = item.link.lower()
    if any(part.lower() in link for part in filters.skip_url_parts):
        return "url"
    text = f"{item.title} {item.summary}"
    for pattern in filters.skip_keywords:
        if re.search(pattern, text, re.I):
            return "keyword"
    return None


def matches_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)
