from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.image_analyzer import analyze_image_quality  # noqa: E402
from app.services.image_preprocess import ImagePreprocessError, preprocess_image  # noqa: E402
from app.services.pdf_export import PdfExportError, export_svg_to_pdf  # noqa: E402
from app.services.preview import write_png_preview  # noqa: E402
from app.services.task_records import build_download_filenames, sanitize_filename  # noqa: E402
from app.services.vectorize_engine import VectorizeError, vectorize_bw_to_svg  # noqa: E402

SAMPLE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
DEFAULT_OPTIONS = {
    "auto_crop": True,
    "grayscale": True,
    "threshold": 128,
    "denoise": True,
    "min_area": 8,
    "invert": False,
    "smooth": 1.0,
    "upscale_factor": 1,
    "output_unit": "mm",
    "output_width_mm": None,
    "output_height_mm": None,
    "dpi": 300,
    "preserve_aspect_ratio": True,
    "canvas_padding_mm": 0,
    "background": "transparent",
}


def iter_samples(samples_dir: Path):
    for category_dir in sorted(path for path in samples_dir.iterdir() if path.is_dir()):
        for image_path in sorted(category_dir.iterdir()):
            if image_path.suffix.lower() in SAMPLE_EXTENSIONS:
                yield category_dir.name, image_path


def run_one(category: str, image_path: Path, output_root: Path) -> dict:
    task_id = f"sample-{sanitize_filename(category)}-{sanitize_filename(image_path.stem)}"
    item_dir = output_root / category / image_path.stem
    item_dir.mkdir(parents=True, exist_ok=True)
    processed_path = item_dir / "processed.png"
    svg_path = item_dir / "result.svg"
    preview_path = item_dir / "preview.png"
    pdf_path = item_dir / "result.pdf"
    result_json_path = item_dir / "result.json"
    now = datetime.now(timezone.utc).isoformat()

    item = {
        "task_id": task_id,
        "original_filename": image_path.name,
        "filename": image_path.name,
        "category": category,
        "created_at": now,
        "updated_at": now,
        "status": "failed",
        "original_url": str(image_path),
        "processed_url": str(processed_path),
        "svg_url": str(svg_path),
        "preview_url": str(preview_path),
        "png_preview_url": str(preview_path),
        "pdf_url": None,
        "result_json_url": str(result_json_path),
        "image_analysis": None,
        "stats": None,
        "svg_stats": None,
        "print_settings": None,
        "warnings": [],
        "download_filenames": build_download_filenames(image_path.name, task_id),
        "customer_name": "",
        "order_no": "",
        "remark": "",
        "manual_status": "unreviewed",
        "tags": [],
        "error": None,
        "outputs": {
            "processed": str(processed_path),
            "svg": str(svg_path),
            "preview": str(preview_path),
            "pdf": str(pdf_path),
            "result_json": str(result_json_path),
        },
        "pdf_status": "not_generated",
    }

    try:
        analysis = analyze_image_quality(image_path)
        options = {**DEFAULT_OPTIONS, **analysis.get("suggested_options", {})}
        processed = preprocess_image(image_path, processed_path, options)
        vector_options = {
            "threshold": 128,
            "min_area": options["min_area"],
            "invert": False,
            "smooth": options["smooth"],
            "mode": "logo_bw",
            "output_unit": options["output_unit"],
            "output_width_mm": options["output_width_mm"],
            "output_height_mm": options["output_height_mm"],
            "dpi": options["dpi"],
            "preserve_aspect_ratio": options["preserve_aspect_ratio"],
            "canvas_padding_mm": options["canvas_padding_mm"],
            "background": options["background"],
        }
        stats = vectorize_bw_to_svg(processed.output_path, svg_path, vector_options)
        write_png_preview(processed.mask, preview_path)

        try:
            export_svg_to_pdf(svg_path, pdf_path)
            item["pdf_url"] = str(pdf_path)
            item["pdf_status"] = "success"
        except PdfExportError as exc:
            item["pdf_status"] = "failed"
            item["warnings"].append(f"PDF 生成失败：{exc}")

        response_stats = {
            "width": stats["width"],
            "height": stats["height"],
            "path_count": stats["path_count"],
            "contour_count": stats["contour_count"],
            "removed_small_contours": stats.get("removed_small_contours", 0),
            "removed_small_holes": stats.get("removed_small_holes", 0),
        }
        item.update(
            {
                "status": "success",
                "image_analysis": analysis,
                "stats": response_stats,
                "svg_stats": response_stats,
                "print_settings": stats.get("print_settings"),
                "warnings": [*analysis.get("warnings", []), *stats.get("warnings", []), *item["warnings"]],
            }
        )
    except (ImagePreprocessError, VectorizeError, OSError, ValueError) as exc:
        item["error"] = str(exc)

    result_json_path.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
    return item


def write_markdown(report: dict, output_path: Path) -> None:
    lines = [
        "# Sample Report",
        "",
        f"- 测试时间: {report['generated_at']}",
        f"- 总图片数量: {report['total']}",
        f"- 成功数量: {report['success']}",
        f"- 失败数量: {report['failed']}",
        "",
        "## 明细",
        "",
        "| 文件 | 分类 | 状态 | 人工状态 | 标签 | 备注 | 适用性 | 输出尺寸 | SVG path | PDF | 下载文件名 | warnings | 失败原因 |",
        "|---|---|---|---|---|---|---|---|---:|---|---|---|---|",
    ]

    for item in report["items"]:
        analysis = item.get("image_analysis") or {}
        stats = item.get("stats") or {}
        print_settings = item.get("print_settings") or {}
        filenames = item.get("download_filenames") or {}
        size = "-"
        if print_settings:
            size = (
                f"{print_settings.get('width_mm', '-')} x {print_settings.get('height_mm', '-')} mm"
                if print_settings.get("output_unit") == "mm"
                else f"{print_settings.get('width_px', '-')} x {print_settings.get('height_px', '-')} px"
            )
        warnings = "<br>".join(item.get("warnings") or [])
        download_names = "<br>".join(value for value in filenames.values())
        lines.append(
            "| {filename} | {category} | {status} | {manual_status} | {tags} | {remark} | {use} | {size} | {paths} | {pdf} | {downloads} | {warnings} | {error} |".format(
                filename=item["filename"],
                category=item["category"],
                status=item["status"],
                manual_status=item.get("manual_status", "unreviewed"),
                tags="、".join(item.get("tags") or []) or "-",
                remark=item.get("remark") or "-",
                use=analysis.get("recommended_use", "-"),
                size=size,
                paths=stats.get("path_count", 0),
                pdf=item.get("pdf_status", "not_generated"),
                downloads=download_names or "-",
                warnings=warnings or "-",
                error=item.get("error") or "-",
            )
        )

    lines.extend(
        [
            "",
            "## 推荐人工复查项",
            "",
            "- recommended_use 为 `caution` 或 `not_recommended` 的图片。",
            "- warnings 中包含低分辨率、细小文字、复杂照片提示的图片。",
            "- path 数量明显过多、边缘锯齿明显或 PDF 生成失败的输出。",
        ]
    )
    output_path.write_text("\n".join(lines), encoding="utf-8")


def run_report(samples_dir: Path | None = None, output_dir: Path | None = None) -> dict:
    samples_dir = samples_dir or ROOT_DIR / "samples"
    output_dir = output_dir or ROOT_DIR / "outputs" / "sample_report"
    output_dir.mkdir(parents=True, exist_ok=True)

    items = [run_one(category, image_path, output_dir) for category, image_path in iter_samples(samples_dir)]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(items),
        "success": sum(1 for item in items if item["status"] == "success"),
        "failed": sum(1 for item in items if item["status"] == "failed"),
        "items": items,
    }

    (output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(report, output_dir / "report.md")
    return report


if __name__ == "__main__":
    report = run_report()
    print(json.dumps({"total": report["total"], "success": report["success"], "failed": report["failed"]}, ensure_ascii=False))
