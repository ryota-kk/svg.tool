from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.utils.config import ORIGINALS_DIR, PROCESSED_DIR, RESULTS_DIR
from app.utils.database import delete_asset, get_asset


class TaskRecordError(ValueError):
    """Raised when a task record cannot be read or written."""


class TaskMetadataError(ValueError):
    """Raised when editable task metadata is invalid."""


TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
WINDOWS_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
MANUAL_STATUS_VALUES = {"unreviewed", "usable", "needs_adjustment", "failed"}
EDITABLE_METADATA_FIELDS = {"customer_name", "order_no", "remark", "manual_status", "tags"}
DEFAULT_TASK_METADATA = {
    "customer_name": "",
    "order_no": "",
    "remark": "",
    "manual_status": "unreviewed",
    "tags": [],
}


def validate_task_id(task_id: str) -> str:
    if not task_id or not TASK_ID_RE.fullmatch(task_id):
        raise TaskRecordError("Invalid task_id.")
    return task_id


def sanitize_filename(filename: str | None, fallback: str = "file") -> str:
    raw_name = Path(filename or "").name
    stem = Path(raw_name).stem if raw_name else fallback
    cleaned = WINDOWS_INVALID_FILENAME_RE.sub("-", stem)
    cleaned = re.sub(r"\s+", "-", cleaned, flags=re.UNICODE)
    cleaned = re.sub(r"-+", "-", cleaned).strip(" .-_")
    return cleaned or fallback


def build_download_filenames(original_filename: str | None, task_id: str) -> dict[str, str]:
    safe_stem = sanitize_filename(original_filename, fallback="")
    if safe_stem:
        return {
            "svg": f"{safe_stem}-vectorized.svg",
            "pdf": f"{safe_stem}-vectorized.pdf",
            "png": f"{safe_stem}-preview.png",
            "json": f"{safe_stem}-result.json",
            "cutline": f"{safe_stem}-cutline.svg",
            "ocr": f"{safe_stem}-ocr.json",
            "text_layout_svg": f"{safe_stem}-text-layout.svg",
            "text_layout_pdf": f"{safe_stem}-text-layout.pdf",
        }
    return {
        "svg": f"vectorized-{task_id}.svg",
        "pdf": f"vectorized-{task_id}.pdf",
        "png": f"preview-{task_id}.png",
        "json": f"result-{task_id}.json",
        "cutline": f"cutline-{task_id}.svg",
        "ocr": f"ocr-{task_id}.json",
        "text_layout_svg": f"text-layout-{task_id}.svg",
        "text_layout_pdf": f"text-layout-{task_id}.pdf",
    }


def result_json_path(task_id: str) -> Path:
    return RESULTS_DIR / validate_task_id(task_id) / "result.json"


def normalize_task_record(item: dict[str, Any]) -> dict[str, Any]:
    task_id = validate_task_id(str(item.get("task_id") or ""))
    normalized = {**item}
    for key, value in DEFAULT_TASK_METADATA.items():
        if key not in normalized:
            normalized[key] = list(value) if isinstance(value, list) else value

    normalized["manual_status"] = (
        normalized["manual_status"] if normalized["manual_status"] in MANUAL_STATUS_VALUES else "unreviewed"
    )
    normalized["tags"] = _normalize_tags(normalized.get("tags"))
    normalized["download_filenames"] = {
        **build_download_filenames(normalized.get("original_filename"), task_id),
        **(normalized.get("download_filenames") or {}),
    }
    normalized["png_preview_url"] = normalized.get("png_preview_url") or normalized.get("preview_url")
    normalized["warnings"] = normalized.get("warnings") or []
    normalized["image_analysis"] = normalized.get("image_analysis") or {}
    normalized["stats"] = normalized.get("stats") or {}
    normalized["print_settings"] = normalized.get("print_settings") or {}
    normalized["cutline_url"] = normalized.get("cutline_url")
    normalized["ocr_url"] = normalized.get("ocr_url")
    normalized["ocr_items"] = normalized.get("ocr_items") or []
    normalized["text_layout_svg_url"] = normalized.get("text_layout_svg_url")
    normalized["text_layout_pdf_url"] = normalized.get("text_layout_pdf_url")
    return normalized


def get_editable_metadata(item: dict[str, Any] | None) -> dict[str, Any]:
    normalized = normalize_task_record(item) if item and item.get("task_id") else {**DEFAULT_TASK_METADATA}
    return {key: normalized[key] for key in EDITABLE_METADATA_FIELDS}


def write_task_result(task_id: str, payload: dict[str, Any]) -> Path:
    normalized = normalize_task_record({**payload, "task_id": task_id})
    path = result_json_path(task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read_task_result(task_id: str) -> dict[str, Any]:
    path = result_json_path(task_id)
    if path.exists():
        return normalize_task_record(json.loads(path.read_text(encoding="utf-8")))

    recovered = recover_task_result(task_id)
    if recovered is None:
        raise TaskRecordError("Task not found.")
    return normalize_task_record(recovered)


def update_task_metadata(task_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    unknown = set(patch) - EDITABLE_METADATA_FIELDS
    if unknown:
        raise TaskMetadataError(f"Fields are not editable: {', '.join(sorted(unknown))}")

    item = read_task_result(task_id)
    updates: dict[str, Any] = {}
    for field in ("customer_name", "order_no", "remark"):
        if field in patch:
            if patch[field] is None:
                updates[field] = ""
            elif isinstance(patch[field], str):
                updates[field] = patch[field].strip()
            else:
                raise TaskMetadataError(f"{field} must be a string.")

    if "manual_status" in patch:
        if patch["manual_status"] not in MANUAL_STATUS_VALUES:
            raise TaskMetadataError("manual_status is invalid.")
        updates["manual_status"] = patch["manual_status"]

    if "tags" in patch:
        if not isinstance(patch["tags"], list):
            raise TaskMetadataError("tags must be an array.")
        updates["tags"] = _normalize_tags(patch["tags"])

    item.update(updates)
    item["updated_at"] = datetime.now(timezone.utc).isoformat()
    write_task_result(task_id, item)
    return read_task_result(task_id)


def list_task_results(
    keyword: str | None = None,
    manual_status: str | None = None,
    recommended_use: str | None = None,
    has_warnings: bool | None = None,
    sort: str = "updated_desc",
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not RESULTS_DIR.exists():
        return items

    for result_path in RESULTS_DIR.glob("*/result.json"):
        try:
            item = normalize_task_record(json.loads(result_path.read_text(encoding="utf-8")))
            if _matches_filters(item, keyword, manual_status, recommended_use, has_warnings):
                items.append(_summarize_task(item))
        except (OSError, json.JSONDecodeError, TaskRecordError):
            continue

    reverse = sort != "created_asc"
    key_name = "created_at" if sort in {"created_desc", "created_asc"} else "updated_at"
    return sorted(items, key=lambda item: item.get(key_name) or item.get("created_at") or "", reverse=reverse)


def recover_task_result(task_id: str) -> dict[str, Any] | None:
    task_id = validate_task_id(task_id)
    asset = get_asset(task_id)
    result_dir = RESULTS_DIR / task_id
    original_path = Path(asset["original_path"]) if asset else _find_original_path(task_id)
    if asset is None and not result_dir.exists() and original_path is None:
        return None

    original_filename = asset["original_filename"] if asset else (original_path.name if original_path else f"{task_id}.png")
    created_at = asset.get("created_at") if asset else datetime.now(timezone.utc).isoformat()
    svg_path = result_dir / "result.svg"
    preview_path = result_dir / "preview.png"
    pdf_path = result_dir / "result.pdf"
    cutline_path = result_dir / "cutline.svg"
    ocr_path = result_dir / "ocr.json"
    text_layout_svg_path = result_dir / "text_layout.svg"
    text_layout_pdf_path = result_dir / "text_layout.pdf"
    processed_path = PROCESSED_DIR / task_id / "processed.png"

    return {
        "task_id": task_id,
        "original_filename": original_filename,
        "created_at": created_at,
        "updated_at": created_at,
        "status": "partial" if not svg_path.exists() else "success",
        "original_url": _original_url(original_path),
        "processed_url": f"/static/processed/{task_id}/processed.png" if processed_path.exists() else None,
        "svg_url": f"/static/results/{task_id}/result.svg" if svg_path.exists() else None,
        "preview_url": f"/static/results/{task_id}/preview.png" if preview_path.exists() else None,
        "png_preview_url": f"/static/results/{task_id}/preview.png" if preview_path.exists() else None,
        "pdf_url": f"/static/results/{task_id}/result.pdf" if pdf_path.exists() else None,
        "cutline_url": f"/static/results/{task_id}/cutline.svg" if cutline_path.exists() else None,
        "ocr_url": f"/static/results/{task_id}/ocr.json" if ocr_path.exists() else None,
        "ocr_items": [],
        "text_layout_svg_url": f"/static/results/{task_id}/text_layout.svg" if text_layout_svg_path.exists() else None,
        "text_layout_pdf_url": f"/static/results/{task_id}/text_layout.pdf" if text_layout_pdf_path.exists() else None,
        "image_analysis": {},
        "stats": {},
        "print_settings": {},
        "warnings": [],
        "download_filenames": build_download_filenames(original_filename, task_id),
        **DEFAULT_TASK_METADATA,
    }


def delete_task_files(task_id: str) -> None:
    task_id = validate_task_id(task_id)
    asset = get_asset(task_id)
    original_path = Path(asset["original_path"]) if asset else _find_original_path(task_id)

    if original_path and _is_within(original_path, ORIGINALS_DIR) and original_path.exists():
        original_path.unlink()

    processed_dir = PROCESSED_DIR / task_id
    if _is_within(processed_dir, PROCESSED_DIR) and processed_dir.exists():
        shutil.rmtree(processed_dir)

    legacy_processed_path = PROCESSED_DIR / f"{task_id}.png"
    if _is_within(legacy_processed_path, PROCESSED_DIR) and legacy_processed_path.exists():
        legacy_processed_path.unlink()

    result_dir = RESULTS_DIR / task_id
    if _is_within(result_dir, RESULTS_DIR) and result_dir.exists():
        shutil.rmtree(result_dir)

    delete_asset(task_id)


def _summarize_task(item: dict[str, Any]) -> dict[str, Any]:
    task_id = validate_task_id(str(item.get("task_id") or ""))
    warnings = item.get("warnings") or []
    image_analysis = item.get("image_analysis") or {}
    stats = item.get("stats") or {}
    return {
        "task_id": task_id,
        "original_filename": item.get("original_filename"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "status": item.get("status", "unknown"),
        "mode": stats.get("mode"),
        "original_url": item.get("original_url"),
        "svg_url": item.get("svg_url"),
        "preview_url": item.get("preview_url"),
        "png_preview_url": item.get("png_preview_url") or item.get("preview_url"),
        "pdf_url": item.get("pdf_url"),
        "cutline_url": item.get("cutline_url"),
        "ocr_url": item.get("ocr_url"),
        "text_layout_svg_url": item.get("text_layout_svg_url"),
        "text_layout_pdf_url": item.get("text_layout_pdf_url"),
        "recommended_use": image_analysis.get("recommended_use"),
        "warnings_count": len(warnings),
        "download_filenames": item.get("download_filenames") or build_download_filenames(item.get("original_filename"), task_id),
        "customer_name": item.get("customer_name", ""),
        "order_no": item.get("order_no", ""),
        "remark": item.get("remark", ""),
        "manual_status": item.get("manual_status", "unreviewed"),
        "tags": item.get("tags", []),
    }


def _matches_filters(
    item: dict[str, Any],
    keyword: str | None,
    manual_status: str | None,
    recommended_use: str | None,
    has_warnings: bool | None,
) -> bool:
    if manual_status and item.get("manual_status") != manual_status:
        return False

    if recommended_use and (item.get("image_analysis") or {}).get("recommended_use") != recommended_use:
        return False

    warnings = item.get("warnings") or []
    if has_warnings is not None and bool(warnings) is not has_warnings:
        return False

    if keyword:
        needle = keyword.casefold()
        haystack = " ".join(
            [
                str(item.get("original_filename") or ""),
                str(item.get("customer_name") or ""),
                str(item.get("order_no") or ""),
                str(item.get("remark") or ""),
                " ".join(str(tag) for tag in item.get("tags") or []),
            ]
        ).casefold()
        if needle not in haystack:
            return False

    return True


def _normalize_tags(tags: Any) -> list[str]:
    if not isinstance(tags, list):
        return []
    normalized = []
    for tag in tags:
        if isinstance(tag, str):
            cleaned = tag.strip()
            if cleaned and cleaned not in normalized:
                normalized.append(cleaned)
    return normalized


def _find_original_path(task_id: str) -> Path | None:
    matches = list(ORIGINALS_DIR.glob(f"{task_id}.*"))
    return matches[0] if matches else None


def _original_url(original_path: Path | None) -> str | None:
    if not original_path:
        return None
    return f"/static/originals/{original_path.name}"


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False
