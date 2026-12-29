import sqlite3
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    slack_id   TEXT PRIMARY KEY,
    username   TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

-- one row per interaction with the bot
-- kind: lookup | self | set | mention | pingword | remind | help
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         INTEGER NOT NULL,
    slack_id   TEXT NOT NULL,
    channel_id TEXT,
    kind       TEXT NOT NULL,
    detail     TEXT,
    outcome    TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);

-- people who get streak reminders in a channel
-- last_slot is the last reminder sent, done_day is the last day we said they'd finished
-- times is like "16:00,21:30", or NULL for the default times
-- base_streak is what their streak was on base_day before that day counted
CREATE TABLE IF NOT EXISTS reminders (
    channel_id TEXT NOT NULL,
    slack_id   TEXT NOT NULL,
    tz         TEXT NOT NULL,
    last_slot  TEXT,
    done_day   TEXT,
    base_day   TEXT,
    base_streak INTEGER,
    times      TEXT,
    PRIMARY KEY (channel_id, slack_id)
);

-- small bits of state kept between restarts, e.g. the last commit that ran
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        # added after the first release
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(reminders)")}
        if "times" not in columns:
            conn.execute("ALTER TABLE reminders ADD COLUMN times TEXT")


def set_username(slack_id, username):
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (slack_id, username, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(slack_id) DO UPDATE SET username = excluded.username, updated_at = excluded.updated_at",
            (slack_id, username, int(time.time())),
        )
        # the saved streak belonged to the old username
        conn.execute("UPDATE reminders SET base_day = NULL, base_streak = NULL WHERE slack_id = ?", (slack_id,))


def get_username(slack_id):
    with connect() as conn:
        row = conn.execute("SELECT username FROM users WHERE slack_id = ?", (slack_id,)).fetchone()
    return row["username"] if row else None


def add_reminder(channel_id, slack_id, tz, times=None, last_slot=None):
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO reminders (channel_id, slack_id, tz, times, last_slot) VALUES (?, ?, ?, ?, ?)",
            (channel_id, slack_id, tz, times, last_slot),
        )


def set_reminder_times(channel_id, slack_id, times, last_slot):
    with connect() as conn:
        conn.execute(
            "UPDATE reminders SET times = ?, last_slot = COALESCE(?, last_slot) WHERE channel_id = ? AND slack_id = ?",
            (times, last_slot, channel_id, slack_id),
        )


def remove_reminder(channel_id, slack_id):
    """Returns True if there was one to remove."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM reminders WHERE channel_id = ? AND slack_id = ?", (channel_id, slack_id))
        return cur.rowcount > 0


def get_reminder(channel_id, slack_id):
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM reminders WHERE channel_id = ? AND slack_id = ?", (channel_id, slack_id)
        ).fetchone()


def get_channel_reminders(channel_id):
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM reminders WHERE channel_id = ? ORDER BY slack_id", (channel_id,)
        ).fetchall()


def get_reminders(slack_id=None):
    """Everyone's reminders, or just one person's."""
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM reminders WHERE ? IS NULL OR slack_id = ? ORDER BY channel_id, slack_id",
            (slack_id, slack_id),
        ).fetchall()


def mark_reminder(channel_id, slack_id, slot, done_day=None):
    with connect() as conn:
        conn.execute(
            "UPDATE reminders SET last_slot = ?, done_day = COALESCE(?, done_day) "
            "WHERE channel_id = ? AND slack_id = ?",
            (slot, done_day, channel_id, slack_id),
        )


def set_base_streak(channel_id, slack_id, day, streak):
    with connect() as conn:
        conn.execute(
            "UPDATE reminders SET base_day = ?, base_streak = ? WHERE channel_id = ? AND slack_id = ?",
            (day, streak, channel_id, slack_id),
        )


def get_meta(key):
    with connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(key, value):
    with connect() as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def log_event(slack_id, kind, channel_id=None, detail=None, outcome=None):
    with connect() as conn:
        conn.execute(
            "INSERT INTO events (ts, slack_id, channel_id, kind, detail, outcome) VALUES (?, ?, ?, ?, ?, ?)",
            (int(time.time()), slack_id, channel_id, kind, detail, outcome),
        )


def stats():
    """Everything the admin home tab shows. Days are UTC."""
    now = int(time.time())
    today_start = now - now % 86400
    with connect() as conn:
        q = lambda sql, *args: conn.execute(sql, args).fetchall()
        one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]
        return {
            "total": one("SELECT COUNT(*) FROM events"),
            "today": one("SELECT COUNT(*) FROM events WHERE ts >= ?", today_start),
            "week": one("SELECT COUNT(*) FROM events WHERE ts >= ?", today_start - 6 * 86400),
            "unique_users": one("SELECT COUNT(DISTINCT slack_id) FROM events"),
            "unique_today": one("SELECT COUNT(DISTINCT slack_id) FROM events WHERE ts >= ?", today_start),
            "linked_users": one("SELECT COUNT(*) FROM users"),
            "errors": one("SELECT COUNT(*) FROM events WHERE outcome = 'error'"),
            "by_kind": q("SELECT kind, COUNT(*) AS n FROM events GROUP BY kind ORDER BY n DESC"),
            "daily": q(
                "SELECT date(ts, 'unixepoch') AS day, COUNT(*) AS n, COUNT(DISTINCT slack_id) AS users "
                "FROM events WHERE ts >= ? GROUP BY day ORDER BY day",
                today_start - 6 * 86400,
            ),
            "top_users": q(
                "SELECT slack_id, COUNT(*) AS n, MAX(ts) AS last FROM events "
                "GROUP BY slack_id ORDER BY n DESC LIMIT 10"
            ),
            "top_lookups": q(
                "SELECT detail, COUNT(*) AS n FROM events WHERE kind IN ('lookup', 'self') AND detail IS NOT NULL "
                "GROUP BY lower(detail) ORDER BY n DESC LIMIT 10"
            ),
            "recent": q("SELECT * FROM events ORDER BY id DESC LIMIT 15"),
            "users": q("SELECT * FROM users ORDER BY updated_at DESC LIMIT 25"),
        }
