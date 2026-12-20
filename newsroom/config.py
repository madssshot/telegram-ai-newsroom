"""Configuration: one YAML file for everything, secrets from the environment.

Any string value may reference an environment variable as ``${NAME}`` or ``${NAME:-default}``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand_env(value):
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


class TelegramConfig(BaseModel):
    bot_token: str
    channel: str = Field(description="@username or numeric id of the channel the bot posts to")
    admins: list[int] = Field(default_factory=list, description="Telegram user ids allowed to control the bot")

    @field_validator("admins", mode="before")
    @classmethod
    def _split_admins(cls, v):
        if isinstance(v, str):
            return [int(x) for x in re.split(r"[,\s]+", v) if x.strip()]
        if isinstance(v, int):
            return [v]
        return v


class LLMConfig(BaseModel):
    provider: Literal["gemini", "openai", "anthropic", "ollama"] = "gemini"
    model: str = "gemini-2.5-flash"
    api_key: str = ""
    base_url: str | None = Field(default=None, description="OpenAI-compatible endpoint (OpenRouter, Groq, LM Studio...)")
    temperature: float = 0.4
    timeout: float = 60.0
    min_interval: float = Field(default=0.0, description="Minimum seconds between requests (free-tier rate limits)")

    @model_validator(mode="after")
    def _check_key(self):
        if self.provider != "ollama" and not self.api_key and not self.base_url:
            raise ValueError(f"llm.api_key is required for provider '{self.provider}'")
        return self


class Source(BaseModel):
    name: str
    url: str
    weight: float = Field(default=1.0, description="Multiplies the score of items from this source")
    tags: list[str] = Field(default_factory=list)


class ChannelProfile(BaseModel):
    name: str = "My channel"
    description: str = "A news channel."
    audience: str = "General readers."
    language: str = "English"
    tone: str = "Neutral, concise, factual."
    signature: str = Field(default="", description="HTML appended to every post, e.g. a link to the channel")
    focus: list[str] = Field(default_factory=list, description="Topics that matter most to the audience")
    avoid: list[str] = Field(default_factory=list, description="Topics that should never be posted")
    examples: list[str] = Field(default_factory=list, description="Sample posts in the channel's style")
    polls: bool = Field(default=False, description="Let the AI attach a poll when a story invites one")


class Filters(BaseModel):
    max_age_hours: float = 6
    skip_url_parts: list[str] = Field(default_factory=list)
    skip_keywords: list[str] = Field(default_factory=list)
    similarity: float = Field(default=0.6, ge=0, le=1, description="Title similarity treated as a duplicate")


class ReviewConfig(BaseModel):
    enabled: bool = True
    min_score: int = Field(default=2, ge=0, le=3)
    max_cards_per_cycle: int = 3
    max_cards_per_hour: int = 6
    max_per_source: int = 1


class AutopilotConfig(BaseModel):
    enabled: bool = False
    every_minutes: int = 45
    min_score: int = Field(default=2, ge=0, le=3)
    hours: str = Field(default="8-22", description="Publishing window, e.g. 8-22; empty for any time")
    max_per_day: int = 20


class BreakingConfig(BaseModel):
    enabled: bool = True
    keywords: list[str] = Field(default_factory=list, description="Regex patterns that mark a story as urgent")
    auto_publish: bool = False
    min_sources: int = Field(default=2, description="Sources that must report a story before it is auto-published")
    max_per_day: int = 3
    max_age_minutes: int = 90


class Schedule(BaseModel):
    fetch_every_minutes: int = 10
    triage_batch: int = 30
    timezone: str = "UTC"


class Config(BaseModel):
    telegram: TelegramConfig
    llm: LLMConfig
    channel: ChannelProfile = ChannelProfile()
    sources: list[Source] = Field(default_factory=list)
    filters: Filters = Filters()
    schedule: Schedule = Schedule()
    review: ReviewConfig = ReviewConfig()
    autopilot: AutopilotConfig = AutopilotConfig()
    breaking: BreakingConfig = BreakingConfig()
    database: str = "data/newsroom.db"

    @model_validator(mode="after")
    def _check_sources(self):
        names = [s.name for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("source names must be unique")
        return self


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}. Copy config.example.yaml to {path.name} first.")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Config.model_validate(_expand_env(raw))


def in_hours(window: str, hour: int) -> bool:
    """True if ``hour`` falls inside a window like ``8-22`` (inclusive start, exclusive end; wraps past midnight)."""
    window = (window or "").strip()
    if not window:
        return True
    start, end = (int(x) for x in window.split("-", 1))
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end
