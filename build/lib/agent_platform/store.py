"""SQLite store for the per-user daily cap and the tool-call audit log."""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
  user_id TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL,
  PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, user_id TEXT NOT NULL,
  thread_id TEXT NOT NULL, tool TEXT NOT NULL, args TEXT NOT NULL,
  ok INTEGER NOT NULL, flagged INTEGER NOT NULL, ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_user ON audit (user_id, ts);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, user_id TEXT NOT NULL,
  thread_id TEXT NOT NULL, model TEXT NOT NULL, outcome TEXT NOT NULL,
  ttft_ms INTEGER, total_ms INTEGER NOT NULL, model_calls INTEGER NOT NULL,
  tool_calls INTEGER NOT NULL, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_ts ON runs (ts);
CREATE TABLE IF NOT EXISTS chats (
  user_id TEXT NOT NULL, conversation_id TEXT NOT NULL, title TEXT NOT NULL,
  created REAL NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY (user_id, conversation_id)
);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def open(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    async def hit_daily(self, user_id: str, cap: int) -> bool:
        """Count one chat for today (UTC). Returns False when the cap is already used up."""
        assert self.conn
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        cur = await self.conn.execute(
            "INSERT INTO usage (user_id, day, count) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, day) DO UPDATE SET count = count + 1 RETURNING count",
            (user_id, day),
        )
        (count,) = await cur.fetchone()
        await self.conn.commit()
        return count <= cap

    async def audit(self, *, user_id, thread_id, tool, args, ok, flagged, ms) -> None:
        assert self.conn
        await self.conn.execute(
            "INSERT INTO audit (ts, user_id, thread_id, tool, args, ok, flagged, ms) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), user_id, thread_id, tool, json.dumps(args)[:500], int(ok),
             int(flagged), ms),
        )
        await self.conn.commit()

    async def recent_audit(self, user_id: str, limit: int = 20) -> list[dict]:
        assert self.conn
        cur = await self.conn.execute(
            "SELECT tool, args, ok, flagged, ms FROM audit WHERE user_id=? "
            "ORDER BY id DESC LIMIT ?", (user_id, limit))
        cols = ["tool", "args", "ok", "flagged", "ms"]
        return [dict(zip(cols, r, strict=True)) for r in await cur.fetchall()]
    
    async def record_run(self, *, user_id: str, thread_id: str, model: str, outcome: str,
                         ttft_ms: int | None, total_ms: int, model_calls: int, tool_calls: int,
                         input_tokens: int, output_tokens: int) -> None:
        """One row per chat run: timing, call counts and token usage. Never the message text."""
        assert self.conn
        await self.conn.execute(
            "INSERT INTO runs (ts, user_id, thread_id, model, outcome, ttft_ms, total_ms, "
            "model_calls, tool_calls, input_tokens, output_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), user_id, thread_id, model, outcome, ttft_ms, total_ms, model_calls,
             tool_calls, input_tokens, output_tokens),
        )
        await self.conn.commit()

    async def touch_chat(self, user_id: str, conversation_id: str, title: str) -> None:
        """Create the chat row on first message, bump its time on later ones."""
        assert self.conn
        now = time.time()
        await self.conn.execute(
            "INSERT INTO chats (user_id, conversation_id, title, created, updated) "
            "VALUES (?,?,?,?,?) ON CONFLICT(user_id, conversation_id) "
            "DO UPDATE SET updated = excluded.updated",
            (user_id, conversation_id, title, now, now),
        )
        await self.conn.commit()

    async def list_chats(self, user_id: str, limit: int = 50) -> list[dict]:
        assert self.conn
        cur = await self.conn.execute(
            "SELECT conversation_id, title, updated FROM chats WHERE user_id=? "
            "ORDER BY updated DESC LIMIT ?", (user_id, limit))
        return [{"id": r[0], "title": r[1], "updated": r[2]} for r in await cur.fetchall()]

    async def delete_chat(self, user_id: str, conversation_id: str) -> bool:
        assert self.conn
        cur = await self.conn.execute(
            "DELETE FROM chats WHERE user_id=? AND conversation_id=?", (user_id, conversation_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def known_chats(self) -> set[tuple[str, str]]:
        assert self.conn
        cur = await self.conn.execute("SELECT user_id, conversation_id FROM chats")
        return {(r[0], r[1]) for r in await cur.fetchall()}

    async def add_chat_if_missing(self, user_id: str, conversation_id: str, title: str,
                                  ts: float) -> None:
        assert self.conn
        await self.conn.execute(
            "INSERT OR IGNORE INTO chats (user_id, conversation_id, title, created, updated) "
            "VALUES (?,?,?,?,?)", (user_id, conversation_id, title, ts, ts))
        await self.conn.commit()
