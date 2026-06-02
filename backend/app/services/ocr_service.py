from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

import cv2
from PIL import Image

from app.services.image_preprocess import ImagePreprocessError, load_image


class OcrError(ValueError):
    """Raised when OCR input cannot be loaded."""


@dataclass
class OcrResult:
    items: list[dict[str, Any]]
    warnings: list[str]
    width: int
    height: int


def run_ocr_on_image(image_path: str | Path, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run OCR with an optional pytesseract backend.

    The service is intentionally replaceable: if pytesseract or the native
    Tesseract binary is unavailable, the API still returns a clear warning and
    an empty item list instead of failing the whole request.
    """

    options = options or {}
    try:
        image = load_image(image_path)
    except ImagePreprocessError as exc:
        raise OcrError(str(exc)) from exc

    height, width = image.shape[:2]
    warnings: list[str] = []
    if str(os.getenv("OCR_ENABLED", "true")).lower() in {"0", "false", "no", "off"}:
        return {
            "items": [],
            "warnings": ["OCR_ENABLED=false，OCR 功能当前被环境变量关闭。"],
            "width": int(width),
            "height": int(height),
        }

    try:
        import pytesseract
        from pytesseract import Output
    except Exception:
        return {
            "items": [],
            "warnings": ["本地 OCR 依赖不可用，请安装 pytesseract 和 Tesseract OCR 后重试。"],
            "width": int(width),
            "height": int(height),
        }

    tesseract_cmd = _resolve_tesseract_cmd()
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

    pil_image = _prepare_pil_image(image, bool(options.get("preprocess", True)))
    lang, language_warnings = _resolve_language(pytesseract, options.get("language", "auto"))
    warnings.extend(language_warnings)

    try:
        data = pytesseract.image_to_data(pil_image, lang=lang, output_type=Output.DICT)
    except Exception as exc:
        return {
            "items": [],
            "warnings": [*warnings, f"OCR 执行失败：{exc}"],
            "width": int(width),
            "height": int(height),
        }

    items = _parse_tesseract_data(data)
    if not items:
        warnings.append("未识别到文字，请换更清晰的图片或手动重排。")

    return {"items": items, "warnings": warnings, "width": int(width), "height": int(height)}


def _prepare_pil_image(image, preprocess: bool) -> Image.Image:
    if image.ndim == 2:
        gray = image
    elif image.ndim == 3 and image.shape[2] == 4:
        gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    if preprocess:
        gray = cv2.bilateralFilter(gray, 5, 45, 45)
        gray = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 8)

    return Image.fromarray(gray)


def _resolve_tesseract_cmd() -> str | None:
    env_path = os.getenv("TESSERACT_CMD")
    if env_path:
        return env_path

    common_paths = [
        Path("C:/Program Files/Tesseract-OCR/tesseract.exe"),
        Path("C:/Program Files (x86)/Tesseract-OCR/tesseract.exe"),
    ]
    for path in common_paths:
        if path.exists():
            return str(path)
    return None


def _normalize_language(language: str | None) -> str:
    if not language or language == "auto":
        return "eng+chi_sim"
    mapping = {
        "zh": "chi_sim",
        "zh-cn": "chi_sim",
        "cn": "chi_sim",
        "en": "eng",
        "eng": "eng",
        "chinese": "chi_sim",
    }
    return mapping.get(language.lower(), language)


def _resolve_language(pytesseract_module, language: str | None) -> tuple[str, list[str]]:
    requested = _normalize_language(language)
    warnings: list[str] = []
    try:
        languages = set(pytesseract_module.get_languages(config=""))
    except Exception as exc:
        return requested, [f"OCR 语言包列表读取失败：{exc}"]

    parts = ["eng", "chi_sim"] if requested == "eng+chi_sim" else [part for part in requested.split("+") if part]
    available_parts = [part for part in parts if part in languages]
    missing_parts = [part for part in parts if part not in languages]
    if missing_parts:
        if "chi_sim" in missing_parts:
            warnings.append("中文 OCR 语言包 chi_sim 不可用，中文识别可能失败。")
        else:
            warnings.append(f"OCR 语言包不可用：{', '.join(missing_parts)}")

    if available_parts:
        return "+".join(available_parts), warnings
    if "eng" in languages:
        warnings.append("请求的 OCR 语言包不可用，已退回 eng。")
        return "eng", warnings
    if languages:
        fallback = sorted(languages)[0]
        warnings.append(f"请求的 OCR 语言包不可用，已退回 {fallback}。")
        return fallback, warnings
    return requested, [*warnings, "未检测到可用 OCR 语言包。"]


def _parse_tesseract_data(data: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    texts = data.get("text", [])
    for index, raw_text in enumerate(texts):
        text = str(raw_text or "").strip()
        if not text:
            continue

        try:
            confidence_value = float(data.get("conf", [])[index])
        except (ValueError, TypeError, IndexError):
            confidence_value = -1.0
        if confidence_value < 0:
            continue

        x = int(data.get("left", [0])[index])
        y = int(data.get("top", [0])[index])
        width = int(data.get("width", [0])[index])
        height = int(data.get("height", [0])[index])
        if width <= 0 or height <= 0:
            continue

        items.append(
            {
                "id": f"text_{len(items) + 1}",
                "text": text,
                "confidence": round(confidence_value / 100, 3),
                "bbox": {"x": x, "y": y, "width": width, "height": height},
                "font_size": max(8, int(round(height * 0.75))),
            }
        )
    return _merge_text_lines(items)


def _merge_text_lines(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge fragmented text items into complete lines based on vertical proximity."""
    if not items:
        return items

    sorted_items = sorted(items, key=lambda item: (item["bbox"]["y"], item["bbox"]["x"]))
    lines: list[list[dict[str, Any]]] = []
    current_line: list[dict[str, Any]] = []

    for item in sorted_items:
        if not current_line:
            current_line.append(item)
            continue

        prev_item = current_line[-1]
        prev_bbox = prev_item["bbox"]
        curr_bbox = item["bbox"]

        avg_height = (prev_bbox["height"] + curr_bbox["height"]) / 2
        y_diff = abs(curr_bbox["y"] - prev_bbox["y"])

        if y_diff < avg_height * 0.5:
            current_line.append(item)
        else:
            lines.append(current_line)
            current_line = [item]

    if current_line:
        lines.append(current_line)

    merged_items: list[dict[str, Any]] = []
    for line_index, line in enumerate(lines):
        line_sorted = sorted(line, key=lambda item: item["bbox"]["x"])

        merged_text = " ".join(item["text"] for item in line_sorted)
        avg_confidence = sum(item["confidence"] for item in line_sorted) / len(line_sorted)

        min_x = min(item["bbox"]["x"] for item in line_sorted)
        min_y = min(item["bbox"]["y"] for item in line_sorted)
        max_x = max(item["bbox"]["x"] + item["bbox"]["width"] for item in line_sorted)
        max_y = max(item["bbox"]["y"] + item["bbox"]["height"] for item in line_sorted)

        merged_items.append({
            "id": f"text_{line_index + 1}",
            "text": merged_text,
            "confidence": round(avg_confidence, 3),
            "bbox": {
                "x": min_x,
                "y": min_y,
                "width": max_x - min_x,
                "height": max_y - min_y,
            },
            "font_size": max(8, int(round((max_y - min_y) * 0.75))),
        })

    return merged_items
