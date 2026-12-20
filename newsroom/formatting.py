"""Turning model output into Telegram HTML."""

from __future__ import annotations

import html
import re

CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.S)
_LIST_RE = re.compile(r"^\s*(?:[•\-–*]|\d{1,2}[.)])\s+")


def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def inline(text: str) -> str:
    """Escape for Telegram HTML and convert **bold** to <b>."""
    return _BOLD_RE.sub(lambda m: f"<b>{m.group(1)}</b>", esc(text))


def format_body(body: str, max_chars: int = 1500) -> str:
    """Paragraphs stay as text, consecutive list lines are grouped into a quote block."""
    body = (body or "").strip()[:max_chars]
    out: list[str] = []
    bullets: list[str] = []

    def flush():
        if bullets:
            out.append("<blockquote>" + "\n".join(bullets) + "</blockquote>")
            bullets.clear()

    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if _LIST_RE.match(line):
            if line.startswith(("-", "–", "*")) and not line.startswith("**"):
                line = "•" + line[1:]
            bullets.append(inline(line))
        else:
            flush()
            out.append(inline(line))
    flush()
    return "\n\n".join(out)


def build_post(title: str, body: str, *, emoji: str = "", source: str = "", link: str = "", signature: str = "") -> str:
    head = f"{emoji.strip()} <b>{inline(title).strip()}</b>".strip()
    parts = [head, format_body(body)]
    footer = []
    if source and link:
        footer.append(f'<a href="{html.escape(link, quote=True)}">{esc(source)}</a>')
    elif source:
        footer.append(esc(source))
    if signature:
        footer.append(signature)
    if footer:
        parts.append(" · ".join(footer))
    return "\n\n".join(p for p in parts if p)


def visible_length(html_text: str) -> int:
    """Length Telegram counts: text without tags and with entities decoded."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", html_text)))


def card_text(item_id: int, source: str, title: str, gist: str, score: int, topic: str, breaking: bool = False) -> str:
    stars = "★" * score + "☆" * (3 - score)
    head = "🚨 <b>BREAKING</b>\n" if breaking else ""
    lines = [f"{head}{stars} <b>{esc(title)}</b>", f"<i>{esc(source)}</i>" + (f" · #{esc(topic)}" if topic else "")]
    if gist:
        lines.append(esc(gist))
    lines.append(f"<code>#{item_id}</code>")
    return "\n".join(lines)
