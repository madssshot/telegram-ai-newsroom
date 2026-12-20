"""Wiring tests for the parts that talk to Telegram, HTTP APIs and MCP, with everything external faked."""

import asyncio

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto

from newsroom.bot import COMMANDS, TelegramNotifier, build_router
from newsroom.config import LLMConfig
from newsroom.llm import LLM
from newsroom.pipeline import Newsroom
from newsroom.publisher import TelegramPublisher
from newsroom.storage import Item

from .conftest import FakeLLM, FakePublisher, make_config, run


class FakeMessage:
    def __init__(self, message_id):
        self.message_id = message_id


class FakeBot:
    def __init__(self, reject_photo=False):
        self.sent = []
        self.reject_photo = reject_photo

    async def send_photo(self, chat_id, photo, caption):
        if self.reject_photo:
            raise TelegramBadRequest(method=SendPhoto(chat_id=chat_id, photo=photo), message="wrong type")
        self.sent.append(("photo", chat_id, caption))
        return FakeMessage(1)

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append(("text", chat_id, text))
        return FakeMessage(2)

    async def send_poll(self, chat_id, question, options, is_anonymous):
        self.sent.append(("poll", chat_id, question))


def test_publisher_photo_text_and_poll():
    bot = FakeBot()
    pub = TelegramPublisher(bot, "@c")
    assert run(pub.publish("short", "https://img/1.jpg", {"q": "Q?", "options": ["a", "b"]})) == 1
    assert [s[0] for s in bot.sent] == ["photo", "poll"]
    bot.sent.clear()
    assert run(pub.publish("x" * 2000, "https://img/1.jpg")) == 2  # too long for a caption
    assert bot.sent[0][0] == "text"


def test_publisher_falls_back_when_photo_rejected():
    bot = FakeBot(reject_photo=True)
    assert run(TelegramPublisher(bot, "@c").publish("short", "https://img/bad")) == 2


def test_notifier_reaches_every_admin_even_if_one_fails():
    class Flaky(FakeBot):
        async def send_message(self, chat_id, text, **kwargs):
            if chat_id == 1:
                raise RuntimeError("blocked")
            return await super().send_message(chat_id, text, **kwargs)

    bot = Flaky()
    item = Item(id=5, source="S", title="T", link="https://x", score=2)
    run(TelegramNotifier(bot, [1, 2]).send_card(item))
    assert [s[1] for s in bot.sent] == [2]


def test_router_and_commands_build(storage):
    room = Newsroom(make_config(), storage, FakeLLM(), FakePublisher())
    router = build_router(room, TelegramNotifier(FakeBot(), [1]), {1})
    assert router.message.handlers and router.callback_query.handlers
    assert {c.command for c in COMMANDS} >= {"status", "fetch", "queue"}


def test_mcp_server_exposes_tools(tmp_path):
    pytest.importorskip("mcp")
    from newsroom.mcp_server import build_server

    cfg = make_config(database=str(tmp_path / "n.db"))
    server = build_server(cfg)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"status", "list_candidates", "draft_post", "publish_draft", "add_source", "set_autopilot"} <= names


def test_llm_retries_on_rate_limit(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    llm = LLM(LLMConfig(provider="openai", model="m", api_key="k"))
    assert run(llm.complete_json("s", "u")) == {"ok": True}
    assert len(calls) == 2
    assert calls[0].headers["authorization"] == "Bearer k"


async def _no_sleep(*_):
    return None
