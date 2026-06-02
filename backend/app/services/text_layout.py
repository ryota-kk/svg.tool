from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from app.utils.config import RESULTS_DIR


class TextLayoutError(ValueError):
    """Raised when text layout SVG generation fails."""


def generate_text_layout_svg(
    task_id: str,
    original_size: dict[str, int],
    ocr_items: list[dict[str, Any]],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    options = options or {}
    width = int(original_size.get("width") or 0)
    height = int(original_size.get("height") or 0)
    if width <= 0 or height <= 0:
        raise TextLayoutError("Original image size is invalid.")

    output_path = RESULTS_DIR / task_id / "text_layout.svg"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_family = html.escape(str(options.get("font_family") or "Arial, sans-serif"), quote=True)
    fill = _safe_color(options.get("fill") or "#000000")

    text_lines = []
    for index, item in enumerate(ocr_items, start=1):
        text = str(item.get("text") or "").strip()
        bbox = item.get("bbox") or {}
        if not text:
            continue
        x = float(bbox.get("x", 0))
        y = float(bbox.get("y", 0))
        box_height = float(bbox.get("height", item.get("font_size") or 16))
        font_size = float(item.get("font_size") or max(8, round(box_height * 0.75)))
        baseline_y = y + font_size
        safe_text = html.escape(text)
        text_id = html.escape(str(item.get("id") or f"text_{index}"), quote=True)
        text_lines.append(
            f'    <text id="{text_id}" x="{_fmt(x)}" y="{_fmt(baseline_y)}" '
            f'font-size="{_fmt(font_size)}" font-family="{font_family}" fill="{fill}">{safe_text}</text>'
        )

    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}px" height="{height}px" viewBox="0 0 {width} {height}">\n'
        '  <g id="ocr-text-layout">\n'
        + "\n".join(text_lines)
        + "\n  </g>\n"
        "</svg>\n"
    )
    output_path.write_text(svg, encoding="utf-8")
    validate_text_layout_svg(output_path)
    return {
        "output_path": str(output_path),
        "width": width,
        "height": height,
        "text_count": len(text_lines),
    }


def validate_text_layout_svg(svg_path: str | Path) -> bool:
    path = Path(svg_path)
    if not path.exists() or path.stat().st_size <= 0:
        raise TextLayoutError("text_layout.svg does not exist or is empty.")
    text = path.read_text(encoding="utf-8")
    lower = text.lower()
    if "<svg" not in lower:
        raise TextLayoutError("text_layout.svg is missing <svg>.")
    if "<text" not in lower:
        raise TextLayoutError("text_layout.svg is missing <text>.")
    if "<image" in lower:
        raise TextLayoutError("text_layout.svg must not contain <image>.")
    if "base64" in lower:
        raise TextLayoutError("text_layout.svg must not contain base64.")
    try:
        ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise TextLayoutError("text_layout.svg is not valid XML.") from exc
    return True


def _safe_color(value: str) -> str:
    text = str(value).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return text.upper()
    return "#000000"


def _fmt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")
