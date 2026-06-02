from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.image_analyzer import analyze_image_quality  # noqa: E402
from app.services.image_preprocess import ImagePreprocessError, prepare_color_image  # noqa: E402
from app.services.pdf_export import PdfExportError, export_svg_to_pdf  # noqa: E402
from app.services.preview import write_svg_png_preview  # noqa: E402
from app.services.task_records import sanitize_filename  # noqa: E402
from app.services.vectorize_engine import VectorizeError, vectorize_color_flat_to_svg  # noqa: E402

SAMPLE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
COLOR_OPTIONS = {
    "mode": "color_flat",
    "auto_crop": True,
    "upscale_factor": 1,
    "color_count": 6,
    "color_tolerance": 24,
    "min_area": 8,
    "smooth": 1.0,
    "remove_background": True,
    "background_color": "auto",
    "output_unit": "px",
    "output_width_mm": None,
    "output_height_mm": None,
    "dpi": 300,
    "preserve_aspect_ratio": True,
    "canvas_padding_mm": 0,
    "background": "transparent",
}

COLOR_PRESETS = [
    {
        "preset_name": "标准彩色 Logo",
        "color_count": 6,
        "color_tolerance": 24,
        "min_area": 8,
        "smooth": 1.0,
        "remove_background": True,
        "description": "适合普通少色块彩色 Logo，优先保持颜色层清晰和路径数量可控。",
    },
    {
        "preset_name": "精细彩色图标",
        "color_count": 10,
        "color_tolerance": 16,
        "min_area": 4,
        "smooth": 0.6,
        "remove_background": True,
        "description": "适合彩色图标和扁平插画，保留更多颜色和小细节。",
    },
    {
        "preset_name": "低清彩色保守",
        "color_count": 8,
        "color_tolerance": 12,
        "min_area": 3,
        "smooth": 0.4,
        "remove_background": True,
        "description": "适合低清彩色图，减少过度合并和误删，但仍建议上传高清原图。",
    },
]


def ensure_sample_images(samples_root: Path) -> None:
    (samples_root / "color_good").mkdir(parents=True, exist_ok=True)
    (samples_root / "color_caution").mkdir(parents=True, exist_ok=True)
    (samples_root / "color_bad").mkdir(parents=True, exist_ok=True)

    _save_if_missing(samples_root / "color_good" / "two_color_logo.png", _draw_two_color_logo)
    _save_if_missing(samples_root / "color_good" / "three_color_logo.png", _draw_three_color_logo)
    _save_if_missing(samples_root / "color_good" / "color_icon.png", _draw_color_icon)
    _save_if_missing(samples_root / "color_good" / "flat_illustration.png", _draw_flat_illustration)
    _save_if_missing(samples_root / "color_good" / "label_blocks.png", _draw_label_blocks)

    _save_if_missing(samples_root / "color_caution" / "gradient_logo.png", _draw_gradient_logo)
    _save_if_missing(samples_root / "color_caution" / "shadow_logo.png", _draw_shadow_logo)
    _save_if_missing(samples_root / "color_caution" / "low_res_color_logo.png", _draw_low_res_logo)
    _save_if_missing(samples_root / "color_caution" / "small_text_label.png", _draw_small_text_label)

    _save_if_missing(samples_root / "color_bad" / "product_photo_like.png", _draw_photo_like)
    _save_if_missing(samples_root / "color_bad" / "complex_gradient.png", _draw_complex_gradient)
    _save_if_missing(samples_root / "color_bad" / "complex_texture.png", _draw_complex_texture)
    _save_if_missing(samples_root / "color_bad" / "qrcode_like.png", _draw_qrcode_like)
    _save_if_missing(samples_root / "color_bad" / "barcode_like.png", _draw_barcode_like)
    _save_if_missing(samples_root / "color_bad" / "many_small_text_label.png", _draw_many_text_label)


def _save_if_missing(path: Path, draw_fn) -> None:
    # Keep the built-in synthetic baseline deterministic across report runs.
    image = draw_fn()
    image.save(path)


def _draw_two_color_logo() -> Image.Image:
    image = Image.new("RGB", (220, 140), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((24, 34, 92, 106), fill="#E53935")
    draw.ellipse((126, 36, 194, 104), fill="#1E88E5")
    return image


def _draw_three_color_logo() -> Image.Image:
    image = Image.new("RGB", (240, 150), "white")
    draw = ImageDraw.Draw(image)
    draw.polygon([(30, 112), (70, 34), (110, 112)], fill="#E53935")
    draw.rectangle((115, 45, 170, 112), fill="#FDD835")
    draw.ellipse((175, 45, 225, 95), fill="#1E88E5")
    return image


def _draw_color_icon() -> Image.Image:
    image = Image.new("RGB", (180, 180), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((36, 36, 144, 144), radius=24, fill="#43A047")
    draw.ellipse((60, 58, 120, 118), fill="#FDD835")
    draw.rectangle((82, 112, 98, 142), fill="#1E88E5")
    return image


def _draw_flat_illustration() -> Image.Image:
    image = Image.new("RGB", (260, 170), "#FFFFFF")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 118, 260, 170), fill="#66BB6A")
    draw.polygon([(40, 118), (102, 54), (168, 118)], fill="#5C6BC0")
    draw.polygon([(108, 118), (174, 38), (240, 118)], fill="#42A5F5")
    draw.ellipse((28, 24, 70, 66), fill="#FDD835")
    return image


def _draw_label_blocks() -> Image.Image:
    image = Image.new("RGB", (280, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 18, 264, 142), outline="#1F2937", width=3)
    draw.rectangle((30, 34, 112, 72), fill="#E53935")
    draw.rectangle((124, 34, 246, 72), fill="#1E88E5")
    draw.rectangle((30, 88, 246, 120), fill="#FDD835")
    return image


def _draw_gradient_logo() -> Image.Image:
    image = Image.new("RGB", (220, 140), "white")
    pixels = image.load()
    for x in range(32, 188):
        for y in range(30, 110):
            t = (x - 32) / 156
            pixels[x, y] = (int(229 * (1 - t) + 30 * t), int(57 * (1 - t) + 136 * t), int(53 * (1 - t) + 229 * t))
    return image


def _draw_shadow_logo() -> Image.Image:
    shadow = Image.new("RGBA", (220, 140), (255, 255, 255, 0))
    draw = ImageDraw.Draw(shadow)
    draw.ellipse((72, 34, 158, 120), fill=(0, 0, 0, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(6))
    image = Image.new("RGBA", (220, 140), (255, 255, 255, 255))
    image.alpha_composite(shadow)
    ImageDraw.Draw(image).ellipse((66, 28, 152, 114), fill="#1E88E5")
    return image.convert("RGB")


def _draw_low_res_logo() -> Image.Image:
    image = _draw_three_color_logo().resize((96, 60), Image.Resampling.BICUBIC)
    return image


def _draw_small_text_label() -> Image.Image:
    image = _draw_label_blocks()
    draw = ImageDraw.Draw(image)
    for row in range(3):
        for col in range(12):
            x = 34 + col * 16
            y = 124 + row * 7
            draw.rectangle((x, y, x + 8, y + 2), fill="#1F2937")
    return image


def _draw_photo_like() -> Image.Image:
    image = Image.new("RGB", (240, 180), "white")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            pixels[x, y] = ((x * 5 + y * 3) % 255, (x * 2 + y * 7) % 255, (x * 11 + y) % 255)
    return image


def _draw_complex_gradient() -> Image.Image:
    image = Image.new("RGB", (240, 180), "white")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            t = x / max(image.width - 1, 1)
            u = y / max(image.height - 1, 1)
            pixels[x, y] = (int(255 * t), int(255 * u), int(255 * (1 - t * u)))
    return image


def _draw_complex_texture() -> Image.Image:
    image = Image.new("RGB", (240, 180), "white")
    colors = ["#E53935", "#1E88E5", "#FDD835", "#43A047", "#8E24AA", "#FB8C00"]
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            base = (x * 17 + y * 29 + (x * y) % 31) % len(colors)
            r, g, b = Image.new("RGB", (1, 1), colors[base]).getpixel((0, 0))
            jitter = ((x * 13 + y * 7) % 51) - 25
            pixels[x, y] = (
                max(0, min(255, r + jitter)),
                max(0, min(255, g + jitter // 2)),
                max(0, min(255, b - jitter)),
            )
    return image


def _draw_qrcode_like() -> Image.Image:
    image = Image.new("RGB", (180, 180), "white")
    draw = ImageDraw.Draw(image)
    for y in range(15):
        for x in range(15):
            if (x * 7 + y * 11 + x * y) % 5 in {0, 1}:
                draw.rectangle((x * 12, y * 12, x * 12 + 11, y * 12 + 11), fill="black")
    return image


def _draw_barcode_like() -> Image.Image:
    image = Image.new("RGB", (240, 120), "white")
    draw = ImageDraw.Draw(image)
    x = 12
    widths = [2, 5, 3, 8, 2, 4, 6, 3, 7, 2, 5, 4, 8, 3, 2]
    for index, width in enumerate(widths * 2):
        if index % 2 == 0:
            draw.rectangle((x, 12, x + width, 96), fill="black")
        x += width + 3
    return image


def _draw_many_text_label() -> Image.Image:
    image = Image.new("RGB", (300, 180), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 290, 170), outline="#333333", width=2)
    for row in range(12):
        for col in range(18):
            x = 18 + col * 15
            y = 22 + row * 11
            draw.rectangle((x, y, x + 8, y + 3), fill="#111111")
    draw.rectangle((18, 140, 130, 158), fill="#E53935")
    draw.rectangle((144, 140, 282, 158), fill="#1E88E5")
    return image


def iter_samples(samples_root: Path):
    for category in ["color_good", "color_caution", "color_bad"]:
        category_dir = samples_root / category
        if not category_dir.exists():
            continue
        for image_path in sorted(category_dir.iterdir()):
            if image_path.suffix.lower() in SAMPLE_EXTENSIONS:
                yield category, image_path


def svg_fill_colors(svg_path: Path) -> list[str]:
    svg = svg_path.read_text(encoding="utf-8")
    return sorted(set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg)))


def preview_has_color_pixels(preview_path: Path) -> bool:
    image = Image.open(preview_path).convert("RGB")
    for red, green, blue in image.getdata():
        if max(red, green, blue) - min(red, green, blue) > 30 and not (
            abs(red - green) < 8 and abs(green - blue) < 8
        ):
            return True
    return False


def run_one(category: str, image_path: Path, output_root: Path) -> dict[str, Any]:
    task_id = f"color-{sanitize_filename(category)}-{sanitize_filename(image_path.stem)}"
    item_dir = output_root / category / image_path.stem
    item_dir.mkdir(parents=True, exist_ok=True)
    processed_path = item_dir / "processed.png"
    svg_path = item_dir / "result.svg"
    preview_path = item_dir / "preview.png"
    pdf_path = item_dir / "result.pdf"
    result_json_path = item_dir / "result.json"
    item: dict[str, Any] = {
        "filename": image_path.name,
        "category": category,
        "status": "failed",
        "mode": "color_flat",
        "color_count": 0,
        "colors": [],
        "path_count": 0,
        "removed_small_contours": 0,
        "warnings": [],
        "recommended_use": None,
        "recommended_mode": None,
        "reason": None,
        "svg_has_color_layers": False,
        "preview_has_color_pixels": False,
        "pdf_generated": False,
        "error": None,
        "outputs": {
            "processed": str(processed_path),
            "svg": str(svg_path),
            "preview": str(preview_path),
            "pdf": str(pdf_path),
            "result_json": str(result_json_path),
        },
    }

    try:
        analysis = analyze_image_quality(image_path)
        options = {**COLOR_OPTIONS}
        processed = prepare_color_image(image_path, processed_path, options)
        stats = vectorize_color_flat_to_svg(processed.output_path, svg_path, options)
        write_svg_png_preview(svg_path, preview_path)
        export_svg_to_pdf(svg_path, pdf_path)

        fills = svg_fill_colors(svg_path)
        color_fills = [fill for fill in fills if fill.upper() not in {"#000000", "#FFFFFF"}]
        has_color_layers = 'id="color-layer-' in svg_path.read_text(encoding="utf-8")
        has_color_preview = preview_has_color_pixels(preview_path)
        hard_warnings = []
        if not has_color_layers:
            hard_warnings.append("SVG 未包含 color-layer")
        if len(fills) < 2 and not analysis["color_analysis"].get("is_grayscale"):
            hard_warnings.append("SVG fill 颜色少于 2 个")
        if not color_fills and not analysis["color_analysis"].get("is_grayscale"):
            hard_warnings.append("SVG fill 只包含黑白颜色")
        if not has_color_preview and not analysis["color_analysis"].get("is_grayscale"):
            hard_warnings.append("preview.png 未检测到彩色像素")
        if "<image" in svg_path.read_text(encoding="utf-8").lower():
            hard_warnings.append("SVG 包含 <image>")
        if "base64" in svg_path.read_text(encoding="utf-8").lower():
            hard_warnings.append("SVG 包含 base64")

        item.update(
            {
                "status": "success" if not hard_warnings else "failed",
                "color_count": stats.get("color_count", 0),
                "colors": stats.get("colors", []),
                "path_count": stats.get("path_count", 0),
                "removed_small_contours": stats.get("removed_small_contours", 0),
                "warnings": [*analysis.get("warnings", []), *stats.get("warnings", []), *hard_warnings],
                "recommended_use": analysis.get("recommended_use"),
                "recommended_mode": analysis.get("recommended_mode"),
                "reason": analysis.get("reason"),
                "svg_has_color_layers": has_color_layers,
                "preview_has_color_pixels": has_color_preview,
                "pdf_generated": pdf_path.exists() and pdf_path.read_bytes().startswith(b"%PDF-"),
                "image_analysis": analysis,
                "svg_fills": fills,
                "stats": stats,
            }
        )
    except (ImagePreprocessError, VectorizeError, PdfExportError, OSError, ValueError) as exc:
        item["error"] = str(exc)

    result_json_path.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
    return item


def write_markdown(report: dict[str, Any], output_path: Path) -> None:
    category_lines = []
    for category, stats in report["category_summary"].items():
        category_lines.append(f"- {category}: {stats['success']}/{stats['total']} success")

    lines = [
        "# Color Flat Sample Report",
        "",
        f"- 测试时间: {report['generated_at']}",
        f"- 总图片数量: {report['total']}",
        f"- 成功数量: {report['success']}",
        f"- 失败数量: {report['failed']}",
        "",
        "## 分类通过率",
        "",
        *category_lines,
        "",
        "## 明细",
        "",
        "| 文件 | 分类 | 状态 | 推荐 | 模式 | 颜色数 | path | 删除碎片 | color-layer | 彩色预览 | PDF | warnings | 失败原因 |",
        "|---|---|---|---|---|---:|---:|---:|---|---|---|---|---|",
    ]

    for item in report["items"]:
        lines.append(
            "| {filename} | {category} | {status} | {use} | {mode} | {colors} | {paths} | {removed} | {layers} | {preview} | {pdf} | {warnings} | {error} |".format(
                filename=item["filename"],
                category=item["category"],
                status=item["status"],
                use=item.get("recommended_use") or "-",
                mode=item.get("recommended_mode") or "-",
                colors=item.get("color_count", 0),
                paths=item.get("path_count", 0),
                removed=item.get("removed_small_contours", 0),
                layers="yes" if item.get("svg_has_color_layers") else "no",
                preview="yes" if item.get("preview_has_color_pixels") else "no",
                pdf="yes" if item.get("pdf_generated") else "no",
                warnings="<br>".join(item.get("warnings") or []) or "-",
                error=item.get("error") or "-",
            )
        )

    lines.extend(
        [
            "",
            "## 建议默认参数",
            "",
        ]
    )
    for preset in COLOR_PRESETS:
        lines.extend(
            [
                f"### {preset['preset_name']}",
                "",
                f"- color_count: {preset['color_count']}",
                f"- color_tolerance: {preset['color_tolerance']}",
                f"- min_area: {preset['min_area']}",
                f"- smooth: {preset['smooth']}",
                f"- remove_background: {preset['remove_background']}",
                f"- 说明: {preset['description']}",
                "",
            ]
        )

    output_path.write_text("\n".join(lines), encoding="utf-8")


def summarize_categories(items: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for item in items:
        stats = summary.setdefault(item["category"], {"total": 0, "success": 0, "failed": 0})
        stats["total"] += 1
        if item["status"] == "success":
            stats["success"] += 1
        else:
            stats["failed"] += 1
    return summary


def run_report(samples_root: Path | None = None, output_dir: Path | None = None) -> dict[str, Any]:
    samples_root = samples_root or ROOT_DIR / "samples"
    output_dir = output_dir or ROOT_DIR / "outputs" / "color_sample_report"
    ensure_sample_images(samples_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    items = [run_one(category, image_path, output_dir) for category, image_path in iter_samples(samples_root)]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(items),
        "success": sum(1 for item in items if item["status"] == "success"),
        "failed": sum(1 for item in items if item["status"] == "failed"),
        "category_summary": summarize_categories(items),
        "recommended_presets": COLOR_PRESETS,
        "items": items,
    }
    (output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(report, output_dir / "report.md")
    return report


if __name__ == "__main__":
    result = run_report()
    print(
        json.dumps(
            {
                "total": result["total"],
                "success": result["success"],
                "failed": result["failed"],
                "output": str(ROOT_DIR / "outputs" / "color_sample_report"),
            },
            ensure_ascii=False,
        )
    )
