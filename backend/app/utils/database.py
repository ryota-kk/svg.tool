import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from app.utils.config import DATABASE_PATH, ensure_storage_dirs


@contextmanager
def get_connection():
    ensure_storage_dirs()
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assets (
                id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                original_path TEXT NOT NULL,
                svg_path TEXT,
                preview_path TEXT,
                created_at TEXT NOT NULL
            )
            """
        )


def create_asset(asset_id: str, original_filename: str, original_path: str) -> None:
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO assets (id, original_filename, original_path, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                asset_id,
                original_filename,
                original_path,
                datetime.now(timezone.utc).isoformat(),
            ),
        )


def get_asset(asset_id: str):
    with get_connection() as connection:
        row = connection.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return dict(row) if row else None


def update_asset_outputs(asset_id: str, svg_path: str, preview_path: str) -> None:
    with get_connection() as connection:
        connection.execute(
            "UPDATE assets SET svg_path = ?, preview_path = ? WHERE id = ?",
            (svg_path, preview_path, asset_id),
        )


def delete_asset(asset_id: str) -> None:
    with get_connection() as connection:
        connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
