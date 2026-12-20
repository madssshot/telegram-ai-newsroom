"""Prompt templates. Everything channel-specific comes from ``ChannelProfile`` in the config."""

from __future__ import annotations

from .config import ChannelProfile


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items)


def channel_brief(ch: ChannelProfile) -> str:
    parts = [f"Channel: {ch.name}. {ch.description}", f"Audience: {ch.audience}"]
    if ch.focus:
        parts.append("Most important topics for this audience:\n" + _bullets(ch.focus))
    if ch.avoid:
        parts.append("Never post about:\n" + _bullets(ch.avoid))
    return "\n".join(parts)


def triage_prompt(ch: ChannelProfile) -> str:
    return f"""You are the news desk of a Telegram channel and decide which stories deserve a post.
{channel_brief(ch)}

Input: a list of ALREADY POSTED titles, then numbered NEW ITEMS in the form "[source] title - snippet".
Return ONLY JSON: {{"items": [{{"id": 1, "s": 0, "topic": "", "dup": false, "breaking": false, "gist": ""}}]}}
with exactly one entry per new item.

- s (0-3) is how much THIS audience needs the story:
  0 = irrelevant, ads, fluff, or a topic the channel avoids;
  1 = ordinary news, fine to skip;
  2 = important or engaging for the audience (decisions that affect people, money, safety, scandals, surprising facts);
  3 = major story the audience must see today.
  Be selective: most items get 0 or 1.
- topic: one short lowercase tag, e.g. politics, economy, tech, crime, world.
- dup: true if it is the same event as an ALREADY POSTED title or as an item with a lower id (compare meaning, any language).
- breaking: true only for urgent events where minutes matter (attacks, disasters, emergencies, major market shocks).
- gist: only when s >= 2, ONE sentence in {ch.language} (max 120 characters) saying what happened; otherwise "".
"""


def writer_prompt(ch: ChannelProfile) -> str:
    poll_rule = (
        '- poll: {"q": question up to 200 characters, "options": 2-4 short answers up to 50 characters} when the story '
        "naturally invites an opinion; null for tragedies, deaths, sensitive topics or when no natural poll exists."
        if ch.polls else "- poll: always null."
    )
    examples = ""
    if ch.examples:
        examples = "\n\nExamples of posts in the channel's style:\n\n" + "\n\n---\n\n".join(ch.examples)
    return f"""You are the editor of a Telegram channel.
{channel_brief(ch)}
Language of every post: {ch.language}.
Tone: {ch.tone}

You get one news item in any language. Rewrite it in your own words in natural, correct {ch.language}.
Never copy sentences from the source and never invent facts, numbers or quotes.

Return ONLY JSON: {{"emoji": str, "title": str, "body": str, "poll": {{"q": str, "options": [str]}} or null}}

- emoji: ONE emoji that matches the topic.
- title: short, clear headline; no emoji, no trailing period, no source name.
- body: short and fact-dense, 150-600 characters. One lead paragraph of 1-2 sentences with the main fact,
  then optionally 2-4 lines starting with "•" for key details (who, what, how much, when, consequences).
  A very simple story needs only the lead paragraph. Wrap the 2-4 most important details
  (numbers, names, dates, decisions) in **double asterisks**; never bold whole sentences.
  Plain text otherwise: no HTML, no links, no hashtags.
{poll_rule}{examples}
"""


def triage_input(recent_titles: list[str], numbered: list[str]) -> str:
    sent = "\n".join(f"- {t}" for t in recent_titles[:60]) or "- (none)"
    return f"ALREADY POSTED:\n{sent}\n\nNEW ITEMS:\n" + "\n".join(numbered)


def writer_input(source: str, title: str, summary: str, link: str) -> str:
    return f"Source: {source}\nTitle: {title}\nText: {summary}\nLink: {link}"
