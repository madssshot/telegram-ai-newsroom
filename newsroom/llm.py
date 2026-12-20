"""Thin JSON-only clients for Gemini, OpenAI-compatible APIs (OpenAI, OpenRouter, Groq, Ollama...) and Anthropic."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Protocol

import httpx

from .config import LLMConfig

log = logging.getLogger(__name__)

OLLAMA_URL = "http://localhost:11434/v1"
OPENAI_URL = "https://api.openai.com/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}


class LLMError(RuntimeError):
    pass


class JSONModel(Protocol):
    async def complete_json(self, system: str, user: str) -> dict: ...


def extract_json(text: str) -> dict:
    """Parse the first JSON object in a model reply, tolerating code fences and chatter around it."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise LLMError(f"model did not return JSON: {text[:200]!r}")


class LLM:
    """One class for every provider; the request shape is picked from ``config.provider``."""

    def __init__(self, config: LLMConfig, on_call=None):
        self.config = config
        self.on_call = on_call
        self._lock = asyncio.Lock()
        self._last = 0.0

    def _request(self, system: str, user: str) -> tuple[str, dict, dict]:
        c = self.config
        if c.provider == "gemini":
            url = GEMINI_URL.format(model=c.model)
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": c.temperature, "responseMimeType": "application/json"},
            }
            return url, {"x-goog-api-key": c.api_key}, body
        if c.provider == "anthropic":
            body = {
                "model": c.model, "max_tokens": 4096, "temperature": c.temperature, "system": system,
                "messages": [{"role": "user", "content": user + "\n\nReply with a single JSON object only."}],
            }
            headers = {"x-api-key": c.api_key, "anthropic-version": "2023-06-01"}
            return c.base_url or ANTHROPIC_URL, headers, body
        # openai and ollama share the OpenAI chat-completions format
        base = c.base_url or (OLLAMA_URL if c.provider == "ollama" else OPENAI_URL)
        body = {
            "model": c.model, "temperature": c.temperature,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        headers = {"Authorization": f"Bearer {c.api_key}"} if c.api_key else {}
        return base.rstrip("/") + "/chat/completions", headers, body

    def _text(self, data: dict) -> str:
        p = self.config.provider
        try:
            if p == "gemini":
                return "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"])
            if p == "anthropic":
                return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected {p} response: {str(data)[:200]}") from exc

    async def complete_json(self, system: str, user: str, attempts: int = 3) -> dict:
        url, headers, body = self._request(system, user)
        delay = 2.0
        for attempt in range(1, attempts + 1):
            async with self._lock:
                wait = self.config.min_interval - (time.monotonic() - self._last)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last = time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=self.config.timeout) as http:
                    resp = await http.post(url, headers=headers, json=body)
                if self.on_call:
                    self.on_call()
                if resp.status_code in RETRY_STATUS and attempt < attempts:
                    log.warning("LLM %s returned %s, retrying in %.0fs", self.config.provider, resp.status_code, delay)
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue
                if resp.status_code >= 400:
                    raise LLMError(f"{self.config.provider} HTTP {resp.status_code}: {resp.text[:300]}")
                return extract_json(self._text(resp.json()))
            except (httpx.HTTPError, LLMError) as exc:
                if attempt >= attempts:
                    raise LLMError(str(exc)) from exc
                log.warning("LLM attempt %d failed: %s", attempt, exc)
                await asyncio.sleep(delay)
                delay *= 2
        raise LLMError("unreachable")
