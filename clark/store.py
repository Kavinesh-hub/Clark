"""SQLite storage shared by the dashboard and the voice agent."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS routines(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, time TEXT,
  days TEXT NOT NULL, created TEXT NOT NULL, last_nudge TEXT);
CREATE TABLE IF NOT EXISTS routine_done(
  routine_id INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY(routine_id, day));
CREATE TABLE IF NOT EXISTS reminders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due TEXT NOT NULL,
  repeat TEXT NOT NULL DEFAULT 'none', done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL, speech TEXT NOT NULL, created TEXT NOT NULL, spoken_by TEXT);
CREATE TABLE IF NOT EXISTS memories(
  id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scripts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, topic TEXT NOT NULL,
  data TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, options TEXT NOT NULL,
  script_id INTEGER, status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
  file TEXT, message TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meals(
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, at TEXT NOT NULL, name TEXT NOT NULL,
  calories REAL NOT NULL, protein_g REAL DEFAULT 0, carbs_g REAL DEFAULT 0, fat_g REAL DEFAULT 0,
  source TEXT DEFAULT 'manual', items TEXT DEFAULT '[]');
CREATE INDEX IF NOT EXISTS meals_day ON meals(day);
CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  recipient TEXT NOT NULL, preview TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS watchlist(symbol TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def stamp(moment: datetime | None = None) -> str:
    return (moment or datetime.now()).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self.db() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def query(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.db() as conn:
            return [dict(row) for row in conn.execute(sql, args)]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def insert(self, sql: str, args: tuple = ()) -> int:
        with self.db() as conn:
            return conn.execute(sql, args).lastrowid

    def execute(self, sql: str, args: tuple = ()) -> int:
        """Returns the number of rows changed."""
        with self.db() as conn:
            return conn.execute(sql, args).rowcount

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # Notifications: shown on the dashboard and spoken once.
    def notify(self, kind: str, title: str, body: str, speech: str | None = None,
               now: datetime | None = None) -> int:
        return self.insert(
            "INSERT INTO notifications(kind,title,body,speech,created) VALUES(?,?,?,?,?)",
            (kind, title, body, speech or f"{title}. {body}", stamp(now)),
        )

    def claim_notification(self, speaker: str, max_age_minutes: int = 30,
                           notification_id: int | None = None) -> dict | None:
        """Reserve one unspoken notification so it is never read out twice."""
        cutoff = stamp(datetime.now() - timedelta(minutes=max_age_minutes))
        sql = "SELECT * FROM notifications WHERE spoken_by IS NULL AND created>=?"
        args: tuple = (cutoff,)
        if notification_id is not None:
            sql += " AND id=?"
            args += (notification_id,)
        for row in self.query(sql + " ORDER BY id", args):
            changed = self.execute(
                "UPDATE notifications SET spoken_by=? WHERE id=? AND spoken_by IS NULL",
                (speaker, row["id"]),
            )
            if changed:
                return row
        return None
