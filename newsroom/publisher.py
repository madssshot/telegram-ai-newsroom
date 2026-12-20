"""Sending posts to the channel."""

from __future__ import annotations

import logging
from typing import Protocol

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import LinkPreviewOptions

from .formatting import CAPTION_LIMIT, visible_length

log = logging.getLogger(__name__)


class Publisher(Protocol):
    async def publish(self, text: str, image: str | None = None, poll: dict | None = None) -> int | None: ...


class TelegramPublisher:
    def __init__(self, bot: Bot, channel: str | int):
        self.bot = bot
        self.channel = channel

    async def publish(self, text: str, image: str | None = None, poll: dict | None = None) -> int | None:
        message_id = None
        if image and visible_length(text) <= CAPTION_LIMIT:
            try:
                msg = await self.bot.send_photo(self.channel, photo=image, caption=text)
                message_id = msg.message_id
            except TelegramBadRequest as exc:
                log.warning("photo rejected (%s), sending as text", exc)
        if message_id is None:
            preview = (
                LinkPreviewOptions(url=image, prefer_large_media=True, show_above_text=True)
                if image else LinkPreviewOptions(is_disabled=True)
            )
            msg = await self.bot.send_message(self.channel, text, link_preview_options=preview)
            message_id = msg.message_id
        if poll:
            try:
                await self.bot.send_poll(self.channel, question=poll["q"], options=poll["options"], is_anonymous=True)
            except TelegramBadRequest as exc:
                log.warning("poll rejected: %s", exc)
        return message_id
