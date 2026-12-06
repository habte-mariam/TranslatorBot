import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import Optional

from config import (
    DB_PATH,
    DEFAULT_LANG,
    DEFAULT_MODE,
    LANGUAGES,
    MAX_HISTORY,
    MODES,
)

logger = logging.getLogger("LanguageAssistant.Database")


@dataclass(frozen=True)
class HistoryEntry:
    original_text: str
    result_text: str
    mode: str
    created_at: str


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with closing(sqlite3.connect(DB_PATH, timeout=20)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")

    with closing(get_db()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                target_lang TEXT NOT NULL DEFAULT 'auto',
                mode TEXT NOT NULL DEFAULT 'translate'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS translation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                original_text TEXT NOT NULL,
                result_text TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_history_user
            ON translation_history(user_id, id DESC)
            """
        )


def get_user_settings(user_id: int) -> tuple[str, str]:
    with closing(get_db()) as conn:
        row = conn.execute(
            "SELECT target_lang, mode FROM user_settings WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    if row is None:
        return DEFAULT_LANG, DEFAULT_MODE

    language, mode = row["target_lang"], row["mode"]
    if language not in LANGUAGES:
        logger.warning("User %s has invalid stored language %r; using default", user_id, language)
        language = DEFAULT_LANG
    if mode not in MODES:
        logger.warning("User %s has invalid stored mode %r; using default", user_id, mode)
        mode = DEFAULT_MODE
    return language, mode


def set_user_settings(
    user_id: int,
    language: Optional[str] = None,
    mode: Optional[str] = None,
) -> None:
    if language is not None and language not in LANGUAGES:
        raise ValueError(f"Invalid language: {language!r}")
    if mode is not None and mode not in MODES:
        raise ValueError(f"Invalid mode: {mode!r}")

    with closing(get_db()) as conn, conn:
        # Insert defaults if the row is missing, then update only the fields provided.
        conn.execute(
            """
            INSERT OR IGNORE INTO user_settings(user_id, target_lang, mode)
            VALUES (?, ?, ?)
            """,
            (user_id, DEFAULT_LANG, DEFAULT_MODE),
        )
        if language is not None:
            conn.execute(
                "UPDATE user_settings SET target_lang = ? WHERE user_id = ?",
                (language, user_id),
            )
        if mode is not None:
            conn.execute(
                "UPDATE user_settings SET mode = ? WHERE user_id = ?",
                (mode, user_id),
            )


def save_history(user_id: int, original: str, result: str, mode: str) -> None:
    with closing(get_db()) as conn, conn:
        conn.execute(
            """
            INSERT INTO translation_history (user_id, original_text, result_text, mode)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, original, result, mode),
        )
        conn.execute(
            """
            DELETE FROM translation_history
            WHERE user_id = ?
              AND id NOT IN (
                  SELECT id FROM translation_history
                  WHERE user_id = ?
                  ORDER BY id DESC
                  LIMIT ?
              )
            """,
            (user_id, user_id, MAX_HISTORY),
        )


def get_history(user_id: int) -> list[HistoryEntry]:
    with closing(get_db()) as conn:
        rows = conn.execute(
            """
            SELECT original_text, result_text, mode, created_at
            FROM translation_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, MAX_HISTORY),
        ).fetchall()

    return [
        HistoryEntry(
            original_text=row["original_text"],
            result_text=row["result_text"],
            mode=row["mode"],
            created_at=row["created_at"],
        )
        for row in rows
    ]


def clear_history(user_id: int) -> None:
    with closing(get_db()) as conn, conn:
        conn.execute("DELETE FROM translation_history WHERE user_id = ?", (user_id,))