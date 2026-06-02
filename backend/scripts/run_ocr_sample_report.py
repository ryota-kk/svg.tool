from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
SAMPLES_DIR = ROOT_DIR / "samples" / "ocr"
OUTPUT_DIR = ROOT_DIR / "outputs" / "ocr_sample_report"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.utils.config import RESULTS_DIR  # noqa: E402


SAMPLE_DEFINITIONS = [
    ("english_simple.png", [("WARNING", (50, 55), 48), ("BATCH A12", (50, 125), 34)], (520, 220)),
    ("chinese_simple.png", [("产品名称", (50, 55), 46), ("净含量 500克", (50, 125), 34)], (560, 220)),
    ("mixed_cn_en.png", [("警告 WARNING", (48, 55), 44), ("Made in China", (52, 125), 34)], (620, 220)),
    ("small_text.png", [("LOT 20260529  低温保存", (30, 38), 22), ("Ingredients: Water Sugar Salt", (30, 82), 20)], (640, 180)),
    ("low_res_text.png", [("LOW RES", (25, 28), 28), ("低清文字", (25, 72), 24)], (260, 130)),
]


def main() -> dict[str, Any]:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_samples()

    client = TestClient(app)
    items = []
    for image_path in sorted(SAMPLES_DIR.glob("*.*")):
        if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            continue
        items.append(_process_sample(client, image_path))

    total = len(items)
    success = sum(1 for item in items if item["status"] == "success")
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": total,
        "success": success,
        "failed": total - success,
        "items": items,
    }
    (OUTPUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT_DIR / "report.md").write_text(_render_markdown(report), encoding="utf-8")
    print(json.dumps({"total": total, "success": success, "failed": total - success, "output_dir": str(OUTPUT_DIR)}, ensure_ascii=False))
    return report


def _ensure_samples() -> None:
    font_candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ]
    for filename, lines, size in SAMPLE_DEFINITIONS:
        path = SAMPLES_DIR / filename
        if path.exists():
            continue
        image = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((8, 8, size[0] - 9, size[1] - 9), outline=(210, 210, 210), width=2)
        for text, position, font_size in lines:
            draw.text(position, text, fill="black", font=_load_font(font_candidates, font_size))
        if filename == "low_res_text.png":
            image = image.resize((size[0] * 2, size[1] * 2), Image.Resampling.NEAREST).resize(size, Image.Resampling.BILINEAR)
        image.save(path)


def _load_font(candidates: list[Path], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _process_sample(client: TestClient, image_path: Path) -> dict[str, Any]:
    warnings: list[str] = []
    try:
        with image_path.open("rb") as file:
            upload_response = client.post("/api/upload", files={"file": (image_path.name, file, _mime_type(image_path))})
        upload_response.raise_for_status()
        task_id = upload_response.json()["task_id"]

        ocr_response = client.post(f"/api/ocr/{task_id}", json={"options": {"language": "auto", "preprocess": True}})
        ocr_response.raise_for_status()
        ocr_payload = ocr_response.json()
        ocr_items = ocr_payload.get("ocr_items", [])
        warnings.extend(ocr_payload.get("warnings", []))

        layout_payload: dict[str, Any] = {}
        if ocr_items:
            edited_items = [dict(item) for item in ocr_items]
            edited_items[0]["text"] = f"{edited_items[0].get('text', '').strip()} OK".strip()
            layout_response = client.post(
                f"/api/ocr-layout/{task_id}",
                json={"items": edited_items, "options": {"font_family": "Arial, sans-serif", "fill": "#000000"}},
            )
            layout_response.raise_for_status()
            layout_payload = layout_response.json()
            warnings.extend(layout_payload.get("warnings", []))

        result_dir = RESULTS_DIR / task_id
        text_layout_svg_path = result_dir / "text_layout.svg"
        ocr_json_path = result_dir / "ocr.json"
        confidences = [float(item.get("confidence", 0)) for item in ocr_items if item.get("confidence") is not None]
        return {
            "filename": image_path.name,
            "task_id": task_id,
            "status": "success" if ocr_items else "warning",
            "recognized_text": [item.get("text", "") for item in ocr_items],
            "item_count": len(ocr_items),
            "avg_confidence": round(mean(confidences), 3) if confidences else 0,
            "warnings": warnings,
            "ocr_json_path": str(ocr_json_path) if ocr_json_path.exists() else None,
            "text_layout_svg_generated": text_layout_svg_path.exists(),
            "text_layout_svg_path": str(text_layout_svg_path) if text_layout_svg_path.exists() else None,
            "text_layout_pdf_url": layout_payload.get("text_layout_pdf_url"),
            "error": None,
        }
    except Exception as exc:
        return {
            "filename": image_path.name,
            "task_id": None,
            "status": "failed",
            "recognized_text": [],
            "item_count": 0,
            "avg_confidence": 0,
            "warnings": warnings,
            "ocr_json_path": None,
            "text_layout_svg_generated": False,
            "text_layout_svg_path": None,
            "text_layout_pdf_url": None,
            "error": str(exc),
        }


def _mime_type(path: Path) -> str:
    if path.suffix.lower() in {".jpg", ".jpeg"}:
        return "image/jpeg"
    return "image/png"


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# OCR Sample Report",
        "",
        f"- Test time: {report['generated_at']}",
        f"- Total: {report['total']}",
        f"- Success: {report['success']}",
        f"- Failed: {report['failed']}",
        "",
        "| File | Status | Item Count | Avg Confidence | Recognized Text | Layout SVG | Warnings | Error |",
        "|---|---|---:|---:|---|---|---|---|",
    ]
    for item in report["items"]:
        text = "<br>".join(_escape_md(value) for value in item["recognized_text"]) or "-"
        warnings = "<br>".join(_escape_md(value) for value in item["warnings"]) or "-"
        lines.append(
            "| {filename} | {status} | {item_count} | {avg_confidence} | {text} | {layout} | {warnings} | {error} |".format(
                filename=_escape_md(item["filename"]),
                status=item["status"],
                item_count=item["item_count"],
                avg_confidence=item["avg_confidence"],
                text=text,
                layout="yes" if item["text_layout_svg_generated"] else "no",
                warnings=warnings,
                error=_escape_md(item["error"] or "-"),
            )
        )
    return "\n".join(lines) + "\n"


def _escape_md(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


if __name__ == "__main__":
    main()
