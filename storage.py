"""SQLite persistence for messages, digests, and user presence."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path("digest.db")


def init_db() -> None:
    """Create all tables if they don't already exist."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id          TEXT PRIMARY KEY,
                channel_id  TEXT NOT NULL,
                channel_name TEXT NOT NULL,
                author_id   TEXT NOT NULL,
                author_name TEXT NOT NULL,
                content     TEXT NOT NULL,
                timestamp   REAL NOT NULL,
                date        TEXT NOT NULL,
                attachments TEXT DEFAULT '[]'
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msg_date ON messages(date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msg_ts   ON messages(timestamp)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS digests (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT NOT NULL,
                digest_type TEXT NOT NULL DEFAULT 'eod',
                content     TEXT NOT NULL,
                created_at  REAL NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_presence (
                user_id   TEXT PRIMARY KEY,
                last_seen REAL NOT NULL
            )
        """)
        conn.commit()


# ── Messages ──────────────────────────────────────────────────────────────────

def store_message(
    msg_id, channel_id, channel_name,
    author_id, author_name, content,
    timestamp: float, attachments: Optional[list] = None,
) -> None:
    date_str = datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            INSERT OR REPLACE INTO messages
              (id, channel_id, channel_name, author_id, author_name,
               content, timestamp, date, attachments)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(msg_id), str(channel_id), channel_name,
            str(author_id), author_name, content,
            timestamp, date_str, json.dumps(attachments or []),
        ))
        conn.commit()


def get_messages_for_date(date_str: str, channel_ids: Optional[list] = None) -> list:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if channel_ids:
            ph = ",".join("?" * len(channel_ids))
            rows = conn.execute(
                f"SELECT * FROM messages WHERE date = ? AND channel_id IN ({ph})"
                " ORDER BY timestamp ASC",
                [date_str] + [str(c) for c in channel_ids],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM messages WHERE date = ? ORDER BY timestamp ASC",
                (date_str,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_messages_since(since_ts: float, channel_ids: Optional[list] = None) -> list:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if channel_ids:
            ph = ",".join("?" * len(channel_ids))
            rows = conn.execute(
                f"SELECT * FROM messages WHERE timestamp > ? AND channel_id IN ({ph})"
                " ORDER BY timestamp ASC",
                [since_ts] + [str(c) for c in channel_ids],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM messages WHERE timestamp > ? ORDER BY timestamp ASC",
                (since_ts,),
            ).fetchall()
        return [dict(r) for r in rows]


# ── Digests ───────────────────────────────────────────────────────────────────

def store_digest(date_str: str, content: str, digest_type: str = "eod") -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO digests (date, digest_type, content, created_at) VALUES (?,?,?,?)",
            (date_str, digest_type, content, datetime.now().timestamp()),
        )
        conn.commit()


def digest_sent_today(date_str: str, digest_type: str = "eod") -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT id FROM digests WHERE date = ? AND digest_type = ? LIMIT 1",
            (date_str, digest_type),
        ).fetchone()
        return row is not None


# ── User presence ─────────────────────────────────────────────────────────────

def get_user_last_seen(user_id) -> Optional[float]:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT last_seen FROM user_presence WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
        return row[0] if row else None


def update_user_last_seen(user_id) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user_presence (user_id, last_seen) VALUES (?, ?)",
            (str(user_id), datetime.now().timestamp()),
        )
        conn.commit()
