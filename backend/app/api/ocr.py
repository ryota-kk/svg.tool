import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field

from app.services.ocr_service import OcrError, run_ocr_on_image
from app.services.pdf_export import PdfExportError, export_svg_to_pdf
from app.services.task_records import (
    TaskRecordError,
    build_download_filenames,
    read_task_result,
    validate_task_id,
    write_task_result,
)
from app.services.text_layout import TextLayoutError, generate_text_layout_svg
from app.utils.config import ORIGINALS_DIR, RESULTS_DIR
from app.utils.database import get_asset

router = APIRouter(tags=["ocr"])

OCR_JSON_FAILURE_WARNING = "ocr.json 保存失败，请稍后重试"
TEXT_LAYOUT_PDF_FAILURE_WARNING = "文字排版 PDF 生成失败，请下载 SVG 后用 Illustrator 打开另存为 PDF"
RESULT_JSON_FAILURE_WARNING = "result.json 保存失败，历史记录可能不会立即显示 OCR 结果"


class OcrOptions(BaseModel):
    language: str = "auto"
    detect_orientation: bool = True
    preprocess: bool = True


class OcrRequest(BaseModel):
    options: OcrOptions | None = None


class BBox(BaseModel):
    x: float
    y: float
    width: float
    height: float


class TextLayoutItem(BaseModel):
    id: str
    text: str
    bbox: BBox
    confidence: float | None = None
    font_size: float | None = Field(default=None, gt=0)


class TextLayoutOptions(BaseModel):
    font_family: str = "Arial, sans-serif"
    fill: str = "#000000"


class TextLayoutRequest(BaseModel):
    items: list[TextLayoutItem]
    options: TextLayoutOptions | None = None


@router.post("/ocr/{task_id}")
def run_ocr(task_id: str, params: OcrRequest = Body(default_factory=OcrRequest)):
    asset = _resolve_ocr_asset(task_id)
    original_path = Path(asset["original_path"])

    try:
        ocr_result = run_ocr_on_image(original_path, (params.options or OcrOptions()).model_dump())
    except OcrError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result_dir = RESULTS_DIR / task_id
    result_dir.mkdir(parents=True, exist_ok=True)
    ocr_path = result_dir / "ocr.json"
    warnings = list(ocr_result.get("warnings", []))
    payload = {
        "task_id": task_id,
        "status": "success",
        "ocr_items": ocr_result.get("items", []),
        "warnings": warnings,
        "width": ocr_result.get("width"),
        "height": ocr_result.get("height"),
    }
    try:
        ocr_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        warnings.append(OCR_JSON_FAILURE_WARNING)

    ocr_url = f"/static/results/{task_id}/ocr.json"
    download_filenames = build_download_filenames(asset["original_filename"], task_id)
    _update_task_with_ocr(
        task_id,
        asset,
        {
            "ocr_url": ocr_url,
            "ocr_items": payload["ocr_items"],
            "download_filenames": download_filenames,
            "warnings": warnings,
        },
        warnings,
    )
    return {
        "task_id": task_id,
        "status": "success",
        "ocr_items": payload["ocr_items"],
        "ocr_url": ocr_url if ocr_path.exists() else None,
        "warnings": warnings,
        "download_filenames": download_filenames,
    }


@router.post("/ocr-layout/{task_id}")
def generate_ocr_layout(task_id: str, params: TextLayoutRequest):
    asset = _resolve_ocr_asset(task_id)
    original_path = Path(asset["original_path"])

    try:
        size = _read_image_size(original_path)
        items = [item.model_dump() for item in params.items]
        stats = generate_text_layout_svg(task_id, size, items, (params.options or TextLayoutOptions()).model_dump())
    except (OcrError, TextLayoutError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result_dir = RESULTS_DIR / task_id
    svg_path = result_dir / "text_layout.svg"
    pdf_path = result_dir / "text_layout.pdf"
    warnings: list[str] = []
    pdf_url = f"/static/results/{task_id}/text_layout.pdf"
    try:
        export_svg_to_pdf(svg_path, pdf_path)
    except PdfExportError:
        pdf_url = None
        warnings.append(TEXT_LAYOUT_PDF_FAILURE_WARNING)

    text_layout_svg_url = f"/static/results/{task_id}/text_layout.svg"
    download_filenames = build_download_filenames(asset["original_filename"], task_id)
    _update_task_with_ocr(
        task_id,
        asset,
        {
            "ocr_items": items,
            "text_layout_svg_url": text_layout_svg_url,
            "text_layout_pdf_url": pdf_url,
            "download_filenames": download_filenames,
            "warnings": warnings,
        },
        warnings,
    )
    return {
        "task_id": task_id,
        "status": "success",
        "text_layout_svg_url": text_layout_svg_url,
        "text_layout_pdf_url": pdf_url,
        "warnings": warnings,
        "stats": stats,
        "download_filenames": download_filenames,
    }


def _read_image_size(image_path: Path) -> dict[str, int]:
    from app.services.image_preprocess import ImagePreprocessError, load_image

    try:
        image = load_image(image_path)
    except ImagePreprocessError as exc:
        raise OcrError(str(exc)) from exc
    height, width = image.shape[:2]
    return {"width": int(width), "height": int(height)}


def _resolve_ocr_asset(task_id: str) -> dict[str, Any]:
    try:
        task_id = validate_task_id(task_id)
    except TaskRecordError as exc:
        raise HTTPException(status_code=404, detail="Task not found or original image missing") from exc

    asset = get_asset(task_id)
    if asset:
        original_path = Path(asset["original_path"])
        if original_path.exists():
            return asset

    original_path = _find_original_path(task_id)
    if not original_path:
        try:
            record = read_task_result(task_id)
        except TaskRecordError:
            record = {}
        original_url = record.get("original_url")
        if original_url:
            candidate = ORIGINALS_DIR / Path(str(original_url)).name
            if candidate.exists():
                original_path = candidate

    if not original_path:
        raise HTTPException(status_code=404, detail="Task not found or original image missing")

    original_filename = original_path.name
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        record = read_task_result(task_id)
        original_filename = record.get("original_filename") or original_filename
        created_at = record.get("created_at") or created_at
    except TaskRecordError:
        pass

    return {
        "id": task_id,
        "original_filename": original_filename,
        "original_path": str(original_path),
        "created_at": created_at,
    }


def _find_original_path(task_id: str) -> Path | None:
    for suffix in (".png", ".jpg", ".jpeg"):
        path = ORIGINALS_DIR / f"{task_id}{suffix}"
        if path.exists():
            return path
    matches = list(ORIGINALS_DIR.glob(f"{task_id}.*"))
    return matches[0] if matches else None


def _update_task_with_ocr(task_id: str, asset: dict[str, Any], updates: dict[str, Any], warnings: list[str]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    original_path = Path(asset["original_path"])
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
            "download_filenames": build_download_filenames(asset["original_filename"], task_id),
        }

    merged_warnings = [*record.get("warnings", []), *updates.pop("warnings", [])]
    record.update(updates)
    record["updated_at"] = now
    record["warnings"] = list(dict.fromkeys(merged_warnings))
    try:
        write_task_result(task_id, record)
    except OSError:
        warnings.append(RESULT_JSON_FAILURE_WARNING)
