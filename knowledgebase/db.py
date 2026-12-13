"""SQLite persistence for the authoritative backend core.

Tables cover the Librarian knowledge base (companies / news pins / market
telemetry), historic bars, app state (bots, plans, backtests, custom
strategies, harvester config, learned weights, agent pipeline) and extension
metadata. The browser's three IndexedDB databases mirror this state.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Dict, List, Optional

from environment.config import DATABASE_PATH

_lock = threading.RLock()
_conn: Optional[sqlite3.Connection] = None


def connection() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
            _conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _init(_conn)
        return _conn


def _init(conn: sqlite3.Connection) -> None:
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS companies (
            ticker TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT,
            ownership TEXT,
            affiliation TEXT,
            authenticity_score REAL DEFAULT 0.5,
            last_updated TEXT
        )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS news_pins (
            id TEXT PRIMARY KEY,
            ticker TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT,
            url TEXT,
            source TEXT,
            impact_level TEXT DEFAULT 'MEDIUM',
            confidence REAL DEFAULT 0.8,
            authenticity_score REAL DEFAULT 0.5,
            sentiment_score REAL DEFAULT 0.0,
            pinned_at TEXT,
            content_hash TEXT UNIQUE,
            topic TEXT DEFAULT 'financial'
        )"""
    )
    # Older databases predate the topic tag; add it in place.
    try:
        c.execute("ALTER TABLE news_pins ADD COLUMN topic TEXT DEFAULT 'financial'")
    except sqlite3.OperationalError:
        pass
    c.execute(
        """CREATE TABLE IF NOT EXISTS market_telemetry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            price REAL NOT NULL,
            volume REAL,
            high_24h REAL,
            low_24h REAL,
            change_pct REAL,
            timestamp TEXT,
            authenticity_score REAL DEFAULT 0.8
        )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS bars (
            symbol TEXT NOT NULL,
            tf TEXT NOT NULL,
            t INTEGER NOT NULL,
            o REAL, h REAL, l REAL, c REAL, v REAL,
            source TEXT,
            PRIMARY KEY (symbol, tf, t)
        )"""
    )
    c.execute("CREATE TABLE IF NOT EXISTS app_state (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS settings (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    c.execute(
        """CREATE TABLE IF NOT EXISTS extensions (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            meta TEXT,
            active INTEGER DEFAULT 1
        )"""
    )
    conn.commit()


def query(sql: str, params: tuple = ()) -> List[sqlite3.Row]:
    with _lock:
        cur = connection().execute(sql, params)
        rows = cur.fetchall()
        cur.close()
        return rows


def execute(sql: str, params: tuple = ()) -> None:
    with _lock:
        conn = connection()
        conn.execute(sql, params)
        conn.commit()


def get_json(table: str, row_id: str) -> Optional[Dict[str, Any]]:
    rows = query(f"SELECT payload FROM {table} WHERE id = ?", (row_id,))
    return json.loads(rows[0]["payload"]) if rows else None


def put_json(table: str, row_id: str, payload: Dict[str, Any]) -> None:
    execute(
        f"INSERT INTO {table} (id, payload) VALUES (?, ?) "
        f"ON CONFLICT(id) DO UPDATE SET payload = excluded.payload",
        (row_id, json.dumps(payload)),
    )


def save_bars(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    with _lock:
        conn = connection()
        conn.executemany(
            "INSERT INTO bars (symbol, tf, t, o, h, l, c, v, source) VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(symbol, tf, t) DO UPDATE SET o=excluded.o, h=excluded.h, l=excluded.l, "
            "c=excluded.c, v=excluded.v, source=excluded.source",
            [
                (
                    r["symbol"], r["tf"], int(r["t"]), r.get("o"), r.get("h"),
                    r.get("l"), r.get("c"), r.get("v", 0), r.get("source", "harvester"),
                )
                for r in rows
                if r.get("symbol") and r.get("c") is not None
            ],
        )
        conn.commit()


def load_bars(symbol: str, tf: str, limit: int = 5000) -> List[Dict[str, Any]]:
    rows = query(
        "SELECT symbol, tf, t, o, h, l, c, v, source FROM bars WHERE symbol = ? AND tf = ? "
        "ORDER BY t ASC LIMIT ?",
        (symbol, tf, limit),
    )
    return [dict(r) for r in rows]
