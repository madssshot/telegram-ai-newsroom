"""Command line: ``newsroom run``, ``newsroom mcp``, ``newsroom check``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

from .config import load_config


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader so secrets can live next to config.yaml without extra dependencies."""
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


async def _check(config) -> int:
    """Fetch every source once and ask the LLM a tiny question, without posting anything."""
    import httpx

    from .llm import LLM, LLMError
    from .sources import fetch_source

    ok = True
    async with httpx.AsyncClient(timeout=20) as http:
        for s in config.sources:
            items = await fetch_source(http, s)
            mark = "✓" if items else "✗"
            ok &= bool(items)
            print(f"{mark} {s.name}: {len(items)} entries")
    try:
        reply = await LLM(config.llm).complete_json("Reply with JSON.", 'Return {"ok": true}')
        print(f"✓ LLM {config.llm.provider}/{config.llm.model}: {reply}")
    except LLMError as exc:
        ok = False
        print(f"✗ LLM {config.llm.provider}/{config.llm.model}: {exc}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="newsroom", description="AI editor for Telegram channels")
    parser.add_argument("command", choices=["run", "mcp", "check"], help="run the bot, start the MCP server, or test config")
    parser.add_argument("-c", "--config", default=os.environ.get("NEWSROOM_CONFIG", "config.yaml"))
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)

    _load_dotenv()
    # MCP talks over stdout, so logs must go to stderr
    logging.basicConfig(level=args.log_level.upper(), stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = load_config(args.config)

    if args.command == "run":
        from .bot import run_bot
        asyncio.run(run_bot(config))
        return 0
    if args.command == "mcp":
        from .mcp_server import run_mcp
        run_mcp(config)
        return 0
    return asyncio.run(_check(config))


if __name__ == "__main__":
    sys.exit(main())
