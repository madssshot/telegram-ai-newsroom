"""SQLite storage. One file, WAL mode, safe to share between the bot and the MCP server."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

# items.status lifecycle:
#   new -> scored | low | dup | stale
#   scored -> carded (shown to admins) -> published | skipped
SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE,
    source TEXT, title TEXT, link TEXT, summary TEXT, image TEXT,
    published_at REAL, created REAL,
    score INTEGER DEFAULT 0, topic TEXT DEFAULT '', gist TEXT DEFAULT '',
    breaking INTEGER DEFAULT 0, status TEXT DEFAULT 'new',
    posted_at REAL, message_id INTEGER
);
CREATE INDEX IF NOT EXISTS items_status ON items(status);
CREATE INDEX IF NOT EXISTS items_created ON items(created);
CREATE TABLE IF NOT EXISTS drafts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER, text TEXT, image TEXT, poll TEXT,
    status TEXT DEFAULT 'new', created REAL
);
CREATE TABLE IF NOT EXISTS sources(
    name TEXT PRIMARY KEY, url TEXT NOT NULL, weight REAL DEFAULT 1.0, enabled INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS events(ts REAL, kind TEXT);
CREATE INDEX IF NOT EXISTS events_kind ON events(kind, ts);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""


def link_key(link: str, title: str = "") -> str:
    base = (link or "").split("#")[0].split("?utm_")[0].rstrip("/").lower() or title.lower()
    return hashlib.sha1(base.encode()).hexdigest()


@dataclass
class Item:
    source: str
    title: str
    link: str
    summary: str = ""
    image: str | None = None
    published_at: float | None = None
    id: int | None = None
    score: int = 0
    topic: str = ""
    gist: str = ""
    breaking: bool = False
    status: str = "new"
    created: float = field(default_factory=time.time)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Item:
        return cls(
            id=row["id"], source=row["source"], title=row["title"], link=row["link"], summary=row["summary"] or "",
            image=row["image"], published_at=row["published_at"], score=row["score"] or 0, topic=row["topic"] or "",
            gist=row["gist"] or "", breaking=bool(row["breaking"]), status=row["status"], created=row["created"],
        )


@dataclass
class Draft:
    id: int
    item_id: int | None
    text: str
    image: str | None
    poll: dict | None
    status: str


class Storage:
    def __init__(self, path: str | Path):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---------- items ----------
    def add_item(self, item: Item) -> int | None:
        """Insert an item; returns its id, or None if the link was already known."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO items(key, source, title, link, summary, image, published_at, created, status)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (link_key(item.link, item.title), item.source, item.title, item.link, item.summary, item.image,
             item.published_at, item.created, item.status),
        )
        self.db.commit()
        return cur.lastrowid if cur.rowcount else None

    def is_known(self, link: str, title: str = "") -> bool:
        return self.db.execute("SELECT 1 FROM items WHERE key=?", (link_key(link, title),)).fetchone() is not None

    def get_item(self, item_id: int) -> Item | None:
        row = self.db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        return Item.from_row(row) if row else None

    def items(self, status: str | tuple[str, ...], limit: int = 100, min_score: int = 0, since: float = 0) -> list[Item]:
        statuses = (status,) if isinstance(status, str) else status
        marks = ",".join("?" * len(statuses))
        rows = self.db.execute(
            f"SELECT * FROM items WHERE status IN ({marks}) AND score>=? AND created>=?"
            " ORDER BY score DESC, created DESC LIMIT ?",
            (*statuses, min_score, since, limit),
        ).fetchall()
        return [Item.from_row(r) for r in rows]

    def recent_titles(self, hours: float = 48, statuses: tuple[str, ...] = ("carded", "published")) -> list[str]:
        marks = ",".join("?" * len(statuses))
        rows = self.db.execute(
            f"SELECT title FROM items WHERE status IN ({marks}) AND created>=? ORDER BY created DESC LIMIT 200",
            (*statuses, time.time() - hours * 3600),
        ).fetchall()
        return [r["title"] for r in rows]

    def search(self, query: str, limit: int = 20) -> list[Item]:
        like = f"%{query}%"
        rows = self.db.execute(
            "SELECT * FROM items WHERE title LIKE ? OR summary LIKE ? ORDER BY created DESC LIMIT ?", (like, like, limit)
        ).fetchall()
        return [Item.from_row(r) for r in rows]

    def update_item(self, item_id: int, **fields) -> None:
        if not fields:
            return
        if "breaking" in fields:
            fields["breaking"] = int(bool(fields["breaking"]))
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE items SET {cols} WHERE id=?", (*fields.values(), item_id))
        self.db.commit()

    def mark_published(self, item_id: int | None, message_id: int | None = None) -> None:
        if item_id:
            self.update_item(item_id, status="published", posted_at=time.time(), message_id=message_id)
        self.log("published")

    # ---------- drafts ----------
    def add_draft(self, item_id: int | None, text: str, image: str | None, poll: dict | None) -> int:
        cur = self.db.execute(
            "INSERT INTO drafts(item_id, text, image, poll, created) VALUES(?,?,?,?,?)",
            (item_id, text, image, json.dumps(poll, ensure_ascii=False) if poll else None, time.time()),
        )
        self.db.commit()
        return cur.lastrowid

    def get_draft(self, draft_id: int) -> Draft | None:
        row = self.db.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not row:
            return None
        return Draft(row["id"], row["item_id"], row["text"], row["image"],
                     json.loads(row["poll"]) if row["poll"] else None, row["status"])

    def set_draft_status(self, draft_id: int, status: str) -> None:
        self.db.execute("UPDATE drafts SET status=? WHERE id=?", (status, draft_id))
        self.db.commit()

    # ---------- runtime sources ----------
    def add_source(self, name: str, url: str, weight: float = 1.0) -> None:
        self.db.execute(
            "INSERT INTO sources(name, url, weight, enabled) VALUES(?,?,?,1)"
            " ON CONFLICT(name) DO UPDATE SET url=excluded.url, weight=excluded.weight, enabled=1",
            (name, url, weight),
        )
        self.db.commit()

    def remove_source(self, name: str) -> bool:
        cur = self.db.execute("UPDATE sources SET enabled=0 WHERE name=?", (name,))
        if not cur.rowcount:
            self.db.execute("INSERT INTO sources(name, url, enabled) VALUES(?, '', 0)", (name,))
        self.db.commit()
        return True

    def source_overrides(self) -> dict[str, sqlite3.Row]:
        return {r["name"]: r for r in self.db.execute("SELECT * FROM sources").fetchall()}

    # ---------- counters & settings ----------
    def log(self, kind: str) -> None:
        self.db.execute("INSERT INTO events(ts, kind) VALUES(?,?)", (time.time(), kind))
        self.db.commit()

    def count(self, kind: str, seconds: float) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM events WHERE kind=? AND ts>=?", (kind, time.time() - seconds)
        ).fetchone()[0]

    def get(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default

    def set(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO kv(k, v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))
        self.db.commit()

    def stats(self) -> dict:
        day = time.time() - 86400
        by_status = dict(self.db.execute(
            "SELECT status, COUNT(*) FROM items WHERE created>=? GROUP BY status", (day,)
        ).fetchall())
        return {
            "items_24h": sum(by_status.values()),
            "by_status_24h": by_status,
            "published_24h": self.count("published", 86400),
            "llm_calls_24h": self.count("llm", 86400),
            "waiting_for_review": len(self.items("carded", limit=1000)),
        }

    def prune(self, days: int = 14) -> None:
        cutoff = time.time() - days * 86400
        self.db.execute("DELETE FROM items WHERE created<? AND status NOT IN ('published')", (cutoff,))
        self.db.execute("DELETE FROM events WHERE ts<?", (cutoff,))
        self.db.commit()
