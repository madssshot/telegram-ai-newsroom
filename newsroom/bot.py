"""Telegram control panel for editors + background loops."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from .config import Config
from .formatting import card_text, esc
from .llm import LLM, LLMError
from .pipeline import Newsroom
from .publisher import TelegramPublisher
from .sources import active_sources
from .storage import Item, Storage

log = logging.getLogger(__name__)

HELP = """<b>telegram-ai-newsroom</b>

/status - what the newsroom is doing
/fetch - collect and score news right now
/queue - best stories waiting for a decision
/autopilot on|off - publish the best story automatically
/pause, /resume - stop or restart collecting
/sources - list sources
/addsource Name https://site/rss - add a feed
/removesource Name - disable a feed

Cards come with buttons: <b>Publish</b> writes and posts immediately, <b>Draft</b> shows the post first."""

COMMANDS = [
    BotCommand(command="status", description="Newsroom status"),
    BotCommand(command="fetch", description="Collect news now"),
    BotCommand(command="queue", description="Stories waiting for a decision"),
    BotCommand(command="autopilot", description="Turn autopilot on or off"),
    BotCommand(command="sources", description="List sources"),
    BotCommand(command="help", description="Help"),
]


def card_kb(item: Item) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Publish", callback_data=f"pub:{item.id}"),
         InlineKeyboardButton(text="✍️ Draft", callback_data=f"draft:{item.id}")],
        [InlineKeyboardButton(text="⏭ Skip", callback_data=f"skip:{item.id}"),
         InlineKeyboardButton(text="🔗 Source", url=item.link)],
    ])


def draft_kb(draft_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Publish", callback_data=f"dpub:{draft_id}"),
         InlineKeyboardButton(text="🔄 Rewrite", callback_data=f"dre:{draft_id}"),
         InlineKeyboardButton(text="🗑 Discard", callback_data=f"ddel:{draft_id}")],
    ])


class TelegramNotifier:
    def __init__(self, bot: Bot, admins: list[int]):
        self.bot = bot
        self.admins = admins

    async def _broadcast(self, text: str, markup: InlineKeyboardMarkup | None = None, preview_url: str | None = None):
        preview = LinkPreviewOptions(url=preview_url, show_above_text=True) if preview_url \
            else LinkPreviewOptions(is_disabled=True)
        for admin in self.admins:
            try:
                await self.bot.send_message(admin, text, reply_markup=markup, link_preview_options=preview)
            except Exception as exc:  # an admin who blocked the bot must not stop the others
                log.warning("cannot reach admin %s: %s", admin, exc)

    async def send_card(self, item: Item) -> None:
        await self._broadcast(card_text(item.id, item.source, item.title, item.gist, item.score, item.topic),
                              card_kb(item))

    async def send_breaking(self, item: Item, published: bool) -> None:
        text = card_text(item.id, item.source, item.title, item.gist, item.score, item.topic, breaking=True)
        if published:
            await self._broadcast(text + "\n\n✅ Published automatically.")
        else:
            await self._broadcast(text, card_kb(item))

    async def send_draft(self, draft_id: int, text: str, image: str | None, poll: dict | None) -> None:
        extra = ""
        if poll:
            extra = "\n\n📊 <i>Poll:</i> " + esc(poll["q"]) + "\n" + "\n".join(f"  • {esc(o)}" for o in poll["options"])
        await self._broadcast(text + extra, draft_kb(draft_id), preview_url=image)


def build_router(room: Newsroom, notifier: TelegramNotifier, admins: set[int]) -> Router:
    router = Router()
    router.message.filter(F.from_user.id.in_(admins))
    router.callback_query.filter(F.from_user.id.in_(admins))
    storage = room.storage

    @router.message(Command("start", "help"))
    async def cmd_help(m: Message):
        await m.answer(HELP)

    @router.message(Command("status"))
    async def cmd_status(m: Message):
        s = storage.stats()
        statuses = ", ".join(f"{k}: {v}" for k, v in sorted(s["by_status_24h"].items())) or "nothing yet"
        await m.answer(
            f"<b>Status</b>\n"
            f"Collecting: {'⏸ paused' if room.paused else '▶️ running'}\n"
            f"Autopilot: {'on' if room.autopilot else 'off'}\n"
            f"Sources: {len(active_sources(room.config, storage))}\n"
            f"Items in 24h: {s['items_24h']} ({statuses})\n"
            f"Published in 24h: {s['published_24h']}\n"
            f"LLM calls in 24h: {s['llm_calls_24h']}\n"
            f"Waiting for review: {s['waiting_for_review']}"
        )

    @router.message(Command("fetch"))
    async def cmd_fetch(m: Message):
        await m.answer("Collecting…")
        new = await room.collect()
        cands = await room.triage()
        await room.route()
        await m.answer(f"Done: {new} new items, {cands} worth a look.")

    @router.message(Command("queue"))
    async def cmd_queue(m: Message):
        items = storage.items(("scored", "carded"), limit=5, min_score=1)
        if not items:
            await m.answer("Nothing is waiting.")
            return
        for item in items:
            await m.answer(card_text(item.id, item.source, item.title, item.gist, item.score, item.topic),
                           reply_markup=card_kb(item), link_preview_options=LinkPreviewOptions(is_disabled=True))

    @router.message(Command("pause"))
    async def cmd_pause(m: Message):
        storage.set("paused", "1")
        await m.answer("⏸ Paused. /resume to continue.")

    @router.message(Command("resume"))
    async def cmd_resume(m: Message):
        storage.set("paused", "0")
        await m.answer("▶️ Running.")

    @router.message(Command("autopilot"))
    async def cmd_autopilot(m: Message, command: CommandObject):
        arg = (command.args or "").strip().lower()
        if arg in ("on", "off"):
            storage.set("autopilot", "1" if arg == "on" else "0")
        cfg = room.config.autopilot
        await m.answer(f"Autopilot: <b>{'on' if room.autopilot else 'off'}</b> "
                       f"(every {cfg.every_minutes} min, score ≥ {cfg.min_score}, hours {cfg.hours or 'any'})")

    @router.message(Command("sources"))
    async def cmd_sources(m: Message):
        lines = [f"• <b>{esc(s.name)}</b> — {esc(s.url)}" for s in active_sources(room.config, storage)]
        await m.answer("\n".join(lines) or "No sources configured.", link_preview_options=LinkPreviewOptions(is_disabled=True))

    @router.message(Command("addsource"))
    async def cmd_addsource(m: Message, command: CommandObject):
        parts = (command.args or "").rsplit(maxsplit=1)
        if len(parts) != 2 or not parts[1].startswith("http"):
            await m.answer("Usage: /addsource Name https://example.com/rss")
            return
        storage.add_source(parts[0].strip(), parts[1].strip())
        await m.answer(f"Added <b>{esc(parts[0])}</b>.")

    @router.message(Command("removesource"))
    async def cmd_removesource(m: Message, command: CommandObject):
        name = (command.args or "").strip()
        if not name:
            await m.answer("Usage: /removesource Name")
            return
        storage.remove_source(name)
        await m.answer(f"Disabled <b>{esc(name)}</b>.")

    async def _drop_buttons(cb: CallbackQuery, note: str):
        with contextlib.suppress(Exception):
            await cb.message.edit_reply_markup(reply_markup=None)
            await cb.message.reply(note)

    @router.callback_query(F.data.regexp(r"^(pub|draft|skip):\d+$"))
    async def on_item(cb: CallbackQuery):
        action, raw_id = cb.data.split(":")
        item_id = int(raw_id)
        item = storage.get_item(item_id)
        if not item:
            await cb.answer("Item not found", show_alert=True)
            return
        if item.status in ("published", "skipped"):
            await cb.answer(f"Already {item.status}", show_alert=True)
            await _drop_buttons(cb, f"Already {item.status}.")
            return
        if action == "skip":
            room.skip_item(item_id)
            await cb.answer("Skipped")
            await _drop_buttons(cb, f"⏭ Skipped by {esc(cb.from_user.full_name)}")
            return
        await cb.answer("Writing…")
        try:
            if action == "pub":
                await room.publish_item(item_id)
                await _drop_buttons(cb, f"✅ Published by {esc(cb.from_user.full_name)}")
            else:
                draft_id = await room.make_draft(item_id)
                d = storage.get_draft(draft_id)
                await notifier.send_draft(draft_id, d.text, d.image, d.poll)
        except (LLMError, ValueError) as exc:
            await cb.message.answer(f"⚠️ {esc(str(exc))[:500]}")

    @router.callback_query(F.data.regexp(r"^(dpub|dre|ddel):\d+$"))
    async def on_draft(cb: CallbackQuery):
        action, raw_id = cb.data.split(":")
        draft = storage.get_draft(int(raw_id))
        if not draft or draft.status != "new":
            await cb.answer("This draft is no longer active", show_alert=True)
            return
        try:
            if action == "dpub":
                await room.publish_draft(draft.id)
                await cb.answer("Published")
                await _drop_buttons(cb, f"✅ Published by {esc(cb.from_user.full_name)}")
            elif action == "ddel":
                storage.set_draft_status(draft.id, "discarded")
                await cb.answer("Discarded")
                await _drop_buttons(cb, "🗑 Discarded")
            else:
                storage.set_draft_status(draft.id, "discarded")
                await cb.answer("Rewriting…")
                with contextlib.suppress(Exception):
                    await cb.message.edit_reply_markup(reply_markup=None)
                new_id = await room.make_draft(draft.item_id)
                d = storage.get_draft(new_id)
                await notifier.send_draft(new_id, d.text, d.image, d.poll)
        except (LLMError, ValueError) as exc:
            await cb.message.answer(f"⚠️ {esc(str(exc))[:500]}")

    return router


async def _loop(name: str, interval: float, fn):
    while True:
        try:
            await fn()
        except Exception:
            log.exception("%s failed", name)
        await asyncio.sleep(interval)


async def run_bot(config: Config) -> None:
    storage = Storage(config.database)
    bot = Bot(config.telegram.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    notifier = TelegramNotifier(bot, config.telegram.admins)
    room = Newsroom(config, storage, LLM(config.llm), TelegramPublisher(bot, config.telegram.channel), notifier)
    if not config.telegram.admins:
        log.warning("telegram.admins is empty: nobody can control the bot")
    dp = Dispatcher()
    dp.include_router(build_router(room, notifier, set(config.telegram.admins)))
    with contextlib.suppress(Exception):
        await bot.set_my_commands(COMMANDS)

    async def prune():
        storage.prune()

    tasks = [
        asyncio.create_task(_loop("cycle", config.schedule.fetch_every_minutes * 60, room.cycle)),
        asyncio.create_task(_loop("autopilot", 60, room.autopilot_tick)),
        asyncio.create_task(_loop("prune", 86400, prune)),
    ]
    log.info("newsroom started: %d sources, channel %s", len(active_sources(config, storage)), config.telegram.channel)
    try:
        await dp.start_polling(bot)
    finally:
        for t in tasks:
            t.cancel()
        await bot.session.close()
