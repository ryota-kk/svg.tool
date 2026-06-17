from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import cutline, ocr, tasks, upload, vectorize
from app.utils.config import STORAGE_DIR, ensure_storage_dirs, get_allowed_origins
from app.utils.database import init_db

ensure_storage_dirs()
init_db()

app = FastAPI(title="Label Vectorizer API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STORAGE_DIR), name="static")
app.mount("/storage", StaticFiles(directory=STORAGE_DIR), name="storage")

app.include_router(upload.router, prefix="/api")
app.include_router(vectorize.router, prefix="/api")
app.include_router(cutline.router, prefix="/api")
app.include_router(ocr.router, prefix="/api")
app.include_router(tasks.router, prefix="/api")


@app.get("/health")
def health_check():
    return {"status": "ok"}
