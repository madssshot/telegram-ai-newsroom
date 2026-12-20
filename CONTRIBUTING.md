# Contributing

Thanks for helping! Bug reports, new example configs and provider integrations are all welcome.

## Development setup

```bash
git clone https://github.com/madssshot/telegram-ai-newsroom
cd telegram-ai-newsroom
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,mcp]"
pytest -q
ruff check .
```

The test suite never touches the network: feeds, the LLM, Telegram and the MCP client are all faked.

## Good first contributions

- **Example configs** for a niche or language in `examples/` (sources + channel profile)
- **New LLM providers** in `newsroom/llm.py` — keep it to one request shape and one response parser
- **Better prompts** — include before/after posts in the pull request

## Pull requests

- Keep changes focused and add a test for new behaviour
- Run `ruff check .` and `pytest -q` before pushing
- Never commit real tokens, API keys or channel data
