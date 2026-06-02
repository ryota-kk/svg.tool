from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field

from app.services.cutline import CutlineError, generate_cutline_from_image
from app.services.task_records import build_download_filenames, read_task_result, write_task_result
from app.utils.config import PROCESSED_DIR, RESULTS_DIR
from app.utils.database import get_asset

router = APIRouter(tags=["cutline"])

RESULT_JSON_FAILURE_WARNING = "result.json 保存失败，刀模线已生成但历史记录可能不会立即显示"


class CutlineOptions(BaseModel):
    threshold: int = Field(default=128, ge=0, le=255)
    invert: bool = False
    smooth: float = Field(default=1.0, ge=0.0, le=10.0)
    padding_px: int = Field(default=0, ge=0, le=500)


class CutlineRequest(BaseModel):
    options: CutlineOptions | None = None


def _resolve_cutline_input(task_id: str, original_path: Path) -> Path:
    processed_path = PROCESSED_DIR / task_id / "processed.png"
    if processed_path.exists():
        return processed_path
    return original_path


@router.post("/cutline/{task_id}")
def generate_cutline(task_id: str, params: CutlineRequest = Body(default_factory=CutlineRequest)):
    asset = get_asset(task_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    original_path = Path(asset["original_path"])
    if not original_path.exists():
        raise HTTPException(status_code=400, detail="Original image file does not exist.")

    options = (params.options or CutlineOptions()).model_dump()
    result_dir = RESULTS_DIR / task_id
    cutline_path = result_dir / "cutline.svg"
    warnings: list[str] = []

    try:
        input_path = _resolve_cutline_input(task_id, original_path)
        stats = generate_cutline_from_image(input_path, cutline_path, options)
    except CutlineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = datetime.now(timezone.utc).isoformat()
    cutline_url = f"/static/results/{task_id}/cutline.svg"
    download_filenames = build_download_filenames(asset["original_filename"], task_id)
    try:
        record = read_task_result(task_id)
    except Exception:
        record = {
            "task_id": task_id,
            "original_filename": asset["original_filename"],
            "created_at": asset["created_at"],
            "status": "partial",
            "original_url": f"/static/originals/{original_path.name}",
            "warnings": [],
            "download_filenames": download_filenames,
        }

    record.update(
        {
            "task_id": task_id,
            "original_filename": record.get("original_filename") or asset["original_filename"],
            "created_at": record.get("created_at") or asset["created_at"],
            "updated_at": now,
            "cutline_url": cutline_url,
            "download_filenames": {**(record.get("download_filenames") or {}), **download_filenames},
        }
    )
    try:
        write_task_result(task_id, record)
    except OSError:
        warnings.append(RESULT_JSON_FAILURE_WARNING)

    return {
        "task_id": task_id,
        "status": "success",
        "cutline_url": cutline_url,
        "warnings": warnings,
        "stats": stats,
        "download_filenames": record.get("download_filenames") or download_filenames,
    }
