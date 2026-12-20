import asyncio

import pytest

from newsroom.config import Config
from newsroom.storage import Item, Storage


def make_config(**overrides) -> Config:
    data = {
        "telegram": {"bot_token": "1:x", "channel": "@test", "admins": "1, 2"},
        "llm": {"provider": "ollama", "model": "test"},
        "channel": {"name": "Test", "language": "English", "polls": True, "signature": "Sig"},
        "sources": [{"name": "A", "url": "http://a"}, {"name": "B", "url": "http://b", "weight": 1.5}],
        "filters": {"max_age_hours": 6},
        "schedule": {"timezone": "UTC"},
    }
    for key, value in overrides.items():
        data[key] = {**data.get(key, {}), **value} if isinstance(value, dict) else value
    return Config.model_validate(data)


class FakeLLM:
    """Answers triage with scores from a dict keyed by title, and writer requests with a fixed post."""

    def __init__(self, scores=None, breaking=(), dups=()):
        self.scores = scores or {}
        self.breaking = set(breaking)
        self.dups = set(dups)
        self.calls = []

    async def complete_json(self, system, user):
        self.calls.append((system, user))
        if "NEW ITEMS" in user:
            items = []
            lines = user.split("NEW ITEMS:\n", 1)[1].splitlines()
            for line in lines:
                num, rest = line.split(". ", 1)
                title = rest.split("] ", 1)[1].split(" - ")[0]
                items.append({"id": int(num), "s": self.scores.get(title, 0), "topic": "test",
                              "dup": title in self.dups, "breaking": title in self.breaking, "gist": f"gist {title}"})
            return {"items": items}
        return {"emoji": "📰", "title": "Rewritten", "body": "Lead with **42**.\n• one\n• two",
                "poll": {"q": "Agree?", "options": ["Yes", "No"]}}


class FakePublisher:
    def __init__(self):
        self.posts = []

    async def publish(self, text, image=None, poll=None):
        self.posts.append((text, image, poll))
        return len(self.posts)


class FakeNotifier:
    def __init__(self):
        self.cards, self.breaking, self.drafts = [], [], []

    async def send_card(self, item):
        self.cards.append(item)

    async def send_breaking(self, item, published):
        self.breaking.append((item, published))

    async def send_draft(self, draft_id, text, image, poll):
        self.drafts.append(draft_id)


def fake_fetcher(items):
    async def fetch(sources):
        return [Item(**vars(i)) for i in items]
    return fetch


@pytest.fixture
def storage():
    return Storage(":memory:")


def run(coro):
    return asyncio.run(coro)
