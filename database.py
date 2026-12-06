import sqlite3
from typing import Optional

from config import (
    DB_PATH,
    DEFAULT_LANG,
    DEFAULT_MODE,
    LANGUAGES,
    MAX_HISTORY,
    MODES,
)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.execute("PRAGMA busy_timeout = 20000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")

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

        conn.commit()


def get_user_settings(user_id: int) -> tuple[str, str]:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT target_lang, mode
            FROM user_settings
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    if row:
        language, mode = row
        if language not in LANGUAGES:
            language = DEFAULT_LANG
        if mode not in MODES:
            mode = DEFAULT_MODE
        return language, mode

    return DEFAULT_LANG, DEFAULT_MODE


def set_user_settings(
    user_id: int,
    language: Optional[str] = None,
    mode: Optional[str] = None,
) -> None:
    current_language, current_mode = get_user_settings(user_id)

    language = language or current_language
    mode = mode or current_mode

    if language not in LANGUAGES or mode not in MODES:
        raise ValueError("Invalid user settings")

    with get_db() as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO user_settings(user_id, target_lang, mode)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id)
                DO UPDATE SET
                    target_lang = excluded.target_lang,
                    mode = excluded.mode
                """,
                (user_id, language, mode),
            )


def save_history(user_id: int, original: str, result: str, mode: str) -> None:
    with get_db() as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO translation_history
                (user_id, original_text, result_text, mode)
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


def get_history(user_id: int) -> list[tuple]:
    with get_db() as conn:
        return conn.execute(
            """
            SELECT original_text, result_text, mode, created_at
            FROM translation_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, MAX_HISTORY),
        ).fetchall()


def clear_history(user_id: int) -> None:
    with get_db() as conn:
        with conn:
            conn.execute(
                "DELETE FROM translation_history WHERE user_id = ?",
                (user_id,),
            )
