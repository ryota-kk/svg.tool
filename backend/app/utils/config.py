import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
STORAGE_DIR = Path(os.getenv("STORAGE_DIR", APP_DIR / "storage"))
ORIGINALS_DIR = STORAGE_DIR / "originals"
PROCESSED_DIR = STORAGE_DIR / "processed"
RESULTS_DIR = STORAGE_DIR / "results"
PREVIEWS_DIR = STORAGE_DIR / "previews"
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", STORAGE_DIR / "label_vectorizer.db"))


def get_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "")
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    if origins:
        return origins
    return [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def ensure_storage_dirs() -> None:
    for directory in (STORAGE_DIR, ORIGINALS_DIR, PROCESSED_DIR, RESULTS_DIR, PREVIEWS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
