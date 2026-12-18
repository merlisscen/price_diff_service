"""Подключение к SQLite и пошаговые миграции схемы."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS: list[tuple[int, str, tuple[str, ...]]] = [
    (
        1,
        "initial_schema",
        (
            """
            CREATE TABLE IF NOT EXISTS suppliers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS comparisons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id INTEGER NOT NULL,
                old_filename TEXT NOT NULL,
                new_filename TEXT NOT NULL,
                alert_threshold_pct REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS diff_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                comparison_id INTEGER NOT NULL,
                sku TEXT NOT NULL,
                name TEXT NOT NULL,
                old_price_kop INTEGER,
                new_price_kop INTEGER,
                delta_kop INTEGER,
                delta_pct REAL,
                old_stock INTEGER,
                new_stock INTEGER,
                status TEXT NOT NULL,
                is_alert INTEGER NOT NULL DEFAULT 0,
                reviewed INTEGER NOT NULL DEFAULT 0,
                comment TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (comparison_id) REFERENCES comparisons(id) ON DELETE CASCADE
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_comparisons_supplier ON comparisons(supplier_id)",
            "CREATE INDEX IF NOT EXISTS idx_diff_items_comparison ON diff_items(comparison_id)",
        ),
    ),
    (
        2,
        "add_summary_note_to_comparisons",
        (
            "ALTER TABLE comparisons ADD COLUMN summary_note TEXT NOT NULL DEFAULT ''",
        ),
    ),
]


def utc_now_iso() -> str:
    """Возвращает текущее время UTC в формате ISO-8601."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _py_lower(value: str | None) -> str:
    """Нижний регистр с поддержкой кириллицы (встроенный LOWER в SQLite только для ASCII)."""
    return value.lower() if value is not None else ""


def connect(db_path: Path) -> sqlite3.Connection:
    """Открывает соединение SQLite с включёнными внешними ключами."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.create_function("py_lower", 1, _py_lower)
    return conn


@contextmanager
def open_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Контекстный менеджер: коммитит при успехе, откатывает при ошибке и закрывает файл."""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def apply_migrations(db_path: Path, *, max_version: int | None = None) -> None:
    """Применяет все ещё не выполненные миграции схемы по порядку."""
    with open_db(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
        applied = {int(row["version"]) for row in rows}

        for version, name, statements in MIGRATIONS:
            if max_version is not None and version > max_version:
                continue
            if version in applied:
                continue
            for sql in statements:
                conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, utc_now_iso()),
            )


def init_db(db_path: Path) -> None:
    """Инициализирует базу данных и накатывает все миграции."""
    apply_migrations(db_path)
