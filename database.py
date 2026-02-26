import sqlite3
import os
import time
import threading

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hr_data.db")

_local = threading.local()


def get_connection():
    """Get a thread-local SQLite connection."""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(DB_PATH)
        _local.conn.row_factory = sqlite3.Row
    return _local.conn


def init_db():
    """Create tables and indexes if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS heart_rate_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL NOT NULL,
            bpm INTEGER NOT NULL,
            rr_interval REAL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hr_timestamp "
        "ON heart_rate_readings (timestamp)"
    )
    conn.commit()
    conn.close()


def insert_reading(bpm, rr_interval=None, timestamp=None):
    """Insert a heart rate reading and return the timestamp used."""
    if timestamp is None:
        timestamp = time.time()
    conn = get_connection()
    conn.execute(
        "INSERT INTO heart_rate_readings (timestamp, bpm, rr_interval) "
        "VALUES (?, ?, ?)",
        (timestamp, bpm, rr_interval),
    )
    conn.commit()
    return timestamp


def get_readings(since_timestamp=None):
    """Retrieve readings, optionally filtered to those since a given timestamp."""
    conn = get_connection()
    if since_timestamp is not None:
        rows = conn.execute(
            "SELECT timestamp, bpm, rr_interval FROM heart_rate_readings "
            "WHERE timestamp >= ? ORDER BY timestamp",
            (since_timestamp,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT timestamp, bpm, rr_interval FROM heart_rate_readings "
            "ORDER BY timestamp"
        ).fetchall()
    return [dict(row) for row in rows]
