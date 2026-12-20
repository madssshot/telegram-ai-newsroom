<div align="center">

# 📰 telegram-ai-newsroom

**An AI editor for your Telegram channel.**
It reads your sources, decides what your audience actually needs, writes posts in your channel's voice and publishes them, with you approving from your phone or on full autopilot.

[![CI](https://github.com/madssshot/telegram-ai-newsroom/actions/workflows/ci.yml/badge.svg)](https://github.com/madssshot/telegram-ai-newsroom/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![aiogram](https://img.shields.io/badge/aiogram-3.x-2CA5E0?logo=telegram&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-server-8A2BE2)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Gemini · OpenAI · Claude · Ollama (free, local) · OpenRouter · Groq

<img src="docs/demo.svg" alt="Review card in the editor bot and the published post in the channel" width="820">

</div>

---

Most "RSS to Telegram" bots repost everything or summarise every headline. A real channel needs an **editor**: someone who throws away 90% of the feed, notices that five outlets wrote about the same event, catches the urgent story in minutes and writes the rest in one consistent voice.

`telegram-ai-newsroom` does exactly that. It grew out of a bot that runs a live news channel, and every feature below exists because the channel needed it.

## Features

- 🧠 **AI triage, not summarising everything.** Headlines are scored 0–3 in batches against *your* audience profile (focus topics, topics to avoid), so one cheap LLM call ranks 30 stories.
- 🧹 **Duplicate killer.** The same event from different outlets and languages is caught twice: by fuzzy title matching before the LLM, and by the LLM comparing meaning.
- ✍️ **Posts in your voice.** Any language, your tone, your examples. Clean Telegram formatting: bold key facts, bullet points in a quote block, source link, your signature, the article image, and an optional poll.
- 👀 **Editor mode.** Cards land in a private bot chat: **Publish**, **Draft** (preview, rewrite, discard) or **Skip**. Several editors can share one bot.
- 🤖 **Autopilot.** Publishes the best story every N minutes inside your working hours, with a daily cap.
- 🚨 **Breaking news.** Urgent stories skip the queue and reach editors at once. Optionally auto-published once several sources confirm them.
- 🔌 **MCP server.** Run the channel from Claude, Cursor or any MCP client: *"What's worth posting right now? Draft the top story and publish it."*
- 🎛 **One YAML file.** Sources, audience, language, tone, schedule and limits; secrets stay in `.env`.
- 💸 **Cheap or free.** Built-in rate limiting for free tiers, or run fully offline with Ollama.
- 🐳 **One command to deploy** with Docker Compose. SQLite, no other services.

## How it works

```mermaid
flowchart LR
    A[RSS / Atom feeds] --> B[Filters<br/>age · keywords · fuzzy dedup]
    B --> C[AI triage<br/>score 0-3 · topic · dup · breaking]
    C -->|breaking| D[🚨 Alert to editors<br/>or auto-publish]
    C -->|score ≥ threshold| E[Review cards<br/>Publish · Draft · Skip]
    C -->|best of the hour| F[Autopilot]
    E --> G[AI writer<br/>your language & tone]
    F --> G
    D --> G
    G --> H[(📣 Telegram channel)]
    M[Claude / Cursor<br/>via MCP] -.-> C & G
```

## Quick start

**1. Create a bot** with [@BotFather](https://t.me/BotFather), add it to your channel as an admin with the right to post, and get your own user id from [@userinfobot](https://t.me/userinfobot).

**2. Get an LLM key.** The [Gemini API](https://aistudio.google.com/apikey) has a free tier that is enough for a typical channel. You can also use OpenAI, Anthropic, any OpenAI-compatible API, or a local model with [Ollama](https://ollama.com) and no key at all.

**3. Configure:**

```bash
git clone https://github.com/madssshot/telegram-ai-newsroom
cd telegram-ai-newsroom
cp .env.example .env                 # bot token, channel, your user id, LLM key
cp config.example.yaml config.yaml   # sources, audience, language, tone, schedule
```

**4. Run** with Docker:

```bash
docker compose up -d
docker compose logs -f
```

or with Python 3.11+:

```bash
pip install -e .
newsroom check   # fetches every source once and pings the LLM; posts nothing
newsroom run
```

Open your bot, send `/fetch`, and the first cards arrive within a minute.

## Configuration

Everything lives in [`config.example.yaml`](config.example.yaml), and every option is commented. The part that matters most is the **channel profile**, because the AI editor judges every story against it:

```yaml
channel:
  name: Tech Pulse
  description: Daily news about technology, AI and startups.
  audience: Developers who want the important stories without the noise.
  language: English            # posts are written in this language, whatever the source language
  tone: Clear, concise and a little witty. Facts first, no hype.
  focus: [AI models and tools, security incidents and outages, startup funding]
  avoid: [celebrity gossip, sponsored content]
  examples: []                 # paste 2-3 of your best posts to teach the style
  polls: true
```

Ready-made profiles:

| Example | Language | LLM |
|---|---|---|
| [`config.example.yaml`](config.example.yaml) | English tech & AI news | Gemini |
| [`examples/lithuania-news.yaml`](examples/lithuania-news.yaml) | Lithuanian national news with breaking alerts | Gemini |
| [`examples/crypto-news.yaml`](examples/crypto-news.yaml) | Russian crypto digest | Ollama (local, free) |

### LLM providers

| `provider` | Notes |
|---|---|
| `gemini` | Google AI Studio key. A generous free tier; set `min_interval: 4` to stay under it |
| `openai` | OpenAI key, **or any OpenAI-compatible API** through `base_url`: OpenRouter, Groq, Together, LM Studio, vLLM |
| `anthropic` | Claude models through the Anthropic API |
| `ollama` | Local models, no key. Defaults to `http://localhost:11434/v1` |

## Editor bot commands

| Command | What it does |
|---|---|
| `/status` | Collected, published and waiting stories, LLM usage |
| `/fetch` | Collect and score news right now |
| `/queue` | Best stories waiting for a decision |
| `/autopilot on\|off` | Toggle automatic publishing |
| `/pause`, `/resume` | Stop or restart collecting |
| `/sources`, `/addsource Name URL`, `/removesource Name` | Manage feeds without a restart |

Only user ids listed in `telegram.admins` can use the bot. Everyone else is ignored.

## MCP: run your channel from Claude or Cursor

```bash
pip install -e ".[mcp]"
```

Add the server to your MCP client. For Claude Desktop, put this in `claude_desktop_config.json`; Claude Code and Cursor use the same block in their own MCP settings:

```json
{
  "mcpServers": {
    "newsroom": {
      "command": "newsroom",
      "args": ["mcp", "--config", "/absolute/path/to/config.yaml"],
      "env": { "BOT_TOKEN": "...", "CHANNEL": "@my_channel", "LLM_API_KEY": "..." }
    }
  }
}
```

Tools: `status`, `list_candidates`, `search_news`, `collect_now`, `draft_post`, `publish_draft`, `publish_custom`, `skip_story`, `list_sources`, `add_source`, `remove_source`, `set_autopilot`.

The MCP server shares the database with the running bot, so you can keep the bot on a server and steer it from your laptop. Your assistant can then handle requests like:

> *"Show me the five best stories from the last hours, draft the one about the outage in a calmer tone, and publish it."*

## FAQ

**How much does it cost?** Headlines are scored 30 at a time and only the chosen stories get a full write-up, so a channel with a couple of dozen sources usually needs well under 200 short LLM calls a day (`/status` shows the real number). That fits the Gemini free tier, costs cents on paid APIs, and nothing with Ollama.

**Does it copy articles?** No. The writer rewrites in its own words from the headline and the feed snippet, and every post links to the source.

**Can several channels share one install?** Run one container per channel, each with its own `config.yaml` and `data/` folder.

**Where are my data?** In `data/newsroom.db` (SQLite). Old unpublished items are pruned after 14 days.

## Roadmap

- [ ] Telegram channels as sources (MTProto)
- [ ] Learning from reactions: sources and topics that perform well get a boost
- [ ] Daily digest post
- [ ] Web dashboard
- [ ] Image generation for stories without a picture

Ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © [madssshot](https://github.com/madssshot)
