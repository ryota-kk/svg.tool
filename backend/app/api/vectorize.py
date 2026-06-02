from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.services.image_analyzer import safe_analyze_image_quality
from app.services.image_preprocess import ImagePreprocessError, prepare_color_image, preprocess_image
from app.services.pdf_export import PdfExportError, export_svg_to_pdf
from app.services.preview import write_png_preview, write_svg_png_preview
from app.services.task_records import build_download_filenames, get_editable_metadata, read_task_result, write_task_result
from app.services.vectorize_engine import VectorizeError, vectorize_bw_to_svg, vectorize_color_flat_to_svg
from app.utils.config import PROCESSED_DIR, RESULTS_DIR
from app.utils.database import get_asset, update_asset_outputs

router = APIRouter(tags=["vectorize"])

PDF_FAILURE_WARNING = "PDF 生成失败，请下载 SVG 后用 Illustrator 打开另存为 PDF"
RESULT_JSON_FAILURE_WARNING = "result.json 保存失败，请重新生成后再试"


class VectorizeOptions(BaseModel):
    auto_crop: bool = True
    grayscale: bool = False
    threshold: int = Field(default=128, ge=0, le=255)
    denoise: bool = True
    min_area: int = Field(default=8, ge=1)
    invert: bool = False
    smooth: float = Field(default=1.0, ge=0.0, le=10.0)
    upscale_factor: int = Field(default=1, ge=1, le=3)
    mode: str = Field(default="logo_bw", pattern="^(logo_bw|color_flat)$")
    # 启用后自动识别文字并生成清晰的 SVG text 元素
    use_ocr_enhancement: bool = False
    color_count: int = Field(default=6, ge=2, le=16)
    color_tolerance: int = Field(default=24, ge=0, le=128)
    remove_background: bool = True
    background_color: str = "auto"
    output_unit: str = Field(default="px", pattern="^(px|mm)$")
    output_width_mm: float | None = Field(default=None, gt=0)
    output_height_mm: float | None = Field(default=None, gt=0)
    dpi: int = Field(default=300, ge=72, le=1200)
    preserve_aspect_ratio: bool = True
    canvas_padding_mm: float = Field(default=0, ge=0, le=100)
    background: str = Field(default="transparent", pattern="^(transparent|white)$")


class VectorizeRequest(BaseModel):
    options: VectorizeOptions | None = None
    threshold: int | None = Field(default=None, ge=0, le=255)
    grayscale: bool | None = None
    invert: bool | None = None
    min_area: int | None = Field(default=None, ge=1)
    smooth: float | None = Field(default=None, ge=0.0, le=10.0)
    upscale_factor: int | None = Field(default=None, ge=1, le=3)
    output_unit: str | None = Field(default=None, pattern="^(px|mm)$")
    output_width_mm: float | None = Field(default=None, gt=0)
    output_height_mm: float | None = Field(default=None, gt=0)
    dpi: int | None = Field(default=None, ge=72, le=1200)
    preserve_aspect_ratio: bool | None = None
    canvas_padding_mm: float | None = Field(default=None, ge=0, le=100)
    background: str | None = Field(default=None, pattern="^(transparent|white)$")
    mode: str | None = Field(default=None, pattern="^(logo_bw|color_flat)$")
    color_count: int | None = Field(default=None, ge=2, le=16)
    color_tolerance: int | None = Field(default=None, ge=0, le=128)
    remove_background: bool | None = None
    background_color: str | None = None
    despeckle: bool | None = None
    crop_whitespace: bool | None = None
    denoise: bool | None = None
    auto_crop: bool | None = None

    def normalized_options(self) -> VectorizeOptions:
        options = self.options.model_copy() if self.options else VectorizeOptions()

        if self.threshold is not None:
            options.threshold = self.threshold
        if self.grayscale is not None:
            options.grayscale = self.grayscale
        if self.invert is not None:
            options.invert = self.invert
        if self.min_area is not None:
            options.min_area = self.min_area
        if self.smooth is not None:
            options.smooth = self.smooth
        if self.upscale_factor is not None:
            options.upscale_factor = self.upscale_factor
        if self.output_unit is not None:
            options.output_unit = self.output_unit
        if self.output_width_mm is not None:
            options.output_width_mm = self.output_width_mm
        if self.output_height_mm is not None:
            options.output_height_mm = self.output_height_mm
        if self.dpi is not None:
            options.dpi = self.dpi
        if self.preserve_aspect_ratio is not None:
            options.preserve_aspect_ratio = self.preserve_aspect_ratio
        if self.canvas_padding_mm is not None:
            options.canvas_padding_mm = self.canvas_padding_mm
        if self.background is not None:
            options.background = self.background
        if self.mode is not None:
            options.mode = self.mode
        if self.color_count is not None:
            options.color_count = self.color_count
        if self.color_tolerance is not None:
            options.color_tolerance = self.color_tolerance
        if self.remove_background is not None:
            options.remove_background = self.remove_background
        if self.background_color is not None:
            options.background_color = self.background_color
        if self.despeckle is not None:
            options.denoise = self.despeckle
        if self.crop_whitespace is not None:
            options.auto_crop = self.crop_whitespace
        if self.denoise is not None:
            options.denoise = self.denoise
        if self.auto_crop is not None:
            options.auto_crop = self.auto_crop

        return options


class VectorizeByBodyRequest(VectorizeRequest):
    task_id: str


def _vectorize_task(task_id: str, options: VectorizeOptions) -> dict:
    print("vectorize mode:", options.mode)
    print("vectorize grayscale:", options.grayscale)
    print("vectorize options:", options.model_dump())
    asset = get_asset(task_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    original_path = Path(asset["original_path"])
    if not original_path.exists():
        raise HTTPException(status_code=400, detail="Original image file does not exist.")

    processed_path = PROCESSED_DIR / task_id / "processed.png"
    result_dir = RESULTS_DIR / task_id
    svg_path = result_dir / "result.svg"
    pdf_path = result_dir / "result.pdf"
    preview_path = result_dir / "preview.png"
    result_json_path = result_dir / "result.json"
    now = datetime.now(timezone.utc).isoformat()
    original_filename = asset["original_filename"]
    try:
        previous_task = read_task_result(task_id)
    except Exception:
        previous_task = None
    metadata = get_editable_metadata(previous_task)
    image_analysis = safe_analyze_image_quality(original_path)
    warnings = list(image_analysis.get("warnings", []))

    is_color_mode = options.mode == "color_flat"
    bw_preprocess_options = {
        "auto_crop": options.auto_crop,
        "grayscale": options.grayscale,
        "threshold": options.threshold,
        "denoise": options.denoise,
        "min_area": options.min_area,
        "invert": options.invert,
        "upscale_factor": options.upscale_factor,
    }
    color_prepare_options = {
        "auto_crop": options.auto_crop,
        "upscale_factor": options.upscale_factor,
    }
    vector_options = {
        "threshold": 128,
        "min_area": options.min_area,
        "invert": False,
        "smooth": options.smooth,
        "mode": options.mode,
        "color_count": options.color_count,
        "color_tolerance": options.color_tolerance,
        "remove_background": options.remove_background,
        "background_color": options.background_color,
        "output_unit": options.output_unit,
        "output_width_mm": options.output_width_mm,
        "output_height_mm": options.output_height_mm,
        "dpi": options.dpi,
        "preserve_aspect_ratio": options.preserve_aspect_ratio,
        "canvas_padding_mm": options.canvas_padding_mm,
        "background": options.background,
    }

    try:
        if is_color_mode:
            processed = prepare_color_image(original_path, processed_path, color_prepare_options)
            stats = vectorize_color_flat_to_svg(processed.output_path, svg_path, vector_options)
        else:
            processed = preprocess_image(original_path, processed_path, bw_preprocess_options)
            stats = vectorize_bw_to_svg(processed.output_path, svg_path, vector_options)
    except (ImagePreprocessError, VectorizeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    warnings.extend(stats.get("warnings", []))
    if is_color_mode and stats.get("color_count", 0) < 2:
        warnings.append("彩色模式只检测到少于 2 个有效颜色层，请确认是否误用了黑白图或参数过度合并颜色")

    preview_url = f"/static/results/{task_id}/preview.png"
    try:
        try:
            write_svg_png_preview(svg_path, preview_path)
        except Exception:
            write_png_preview(processed.image if is_color_mode else processed.mask, preview_path)
    except Exception as exc:
        preview_url = None
        warnings.append(f"PNG 预览图生成失败：{exc}")

    pdf_url = f"/static/results/{task_id}/result.pdf"
    try:
        export_svg_to_pdf(svg_path, pdf_path)
    except PdfExportError:
        pdf_url = None
        warnings.append(PDF_FAILURE_WARNING)

    update_asset_outputs(task_id, str(svg_path), str(preview_path))

    # OCR 增强集成（可选）
    ocr_items = []
    if options.use_ocr_enhancement:
        try:
            from app.services.ocr_service import run_ocr_on_image
            from app.services.ocr_merge import merge_ocr_text_to_svg

            print(f"[DEBUG] OCR 增强已启用，开始识别文字...")
            ocr_result = run_ocr_on_image(original_path, {"language": "auto", "preprocess": True})
            ocr_items = ocr_result.get("items", [])
            warnings.extend(ocr_result.get("warnings", []))
            print(f"[DEBUG] OCR 识别完成，识别到 {len(ocr_items)} 个文本项")

            if ocr_items:
                print(f"[DEBUG] 开始合并文字到 SVG: {svg_path}")
                merge_result = merge_ocr_text_to_svg(
                    svg_path,
                    ocr_items,
                    {"font_family": "Microsoft YaHei, Arial, sans-serif", "min_confidence": 0.3}
                )
                print(f"[DEBUG] 合并结果: {merge_result}")
                if not merge_result.get("success"):
                    warnings.append(f"文字合并失败：{merge_result.get('error', '未知错误')}")
                else:
                    text_count = merge_result.get('text_count', 0)
                    skipped_count = merge_result.get('skipped_count', 0)
                    warnings.append(f"已识别并合并 {text_count} 个文字区域（跳过 {skipped_count} 个低置信度文字）")
            else:
                print(f"[DEBUG] OCR 未识别到文字")
        except Exception as exc:
            import traceback
            print(f"[DEBUG] OCR 增强异常: {traceback.format_exc()}")
            warnings.append(f"OCR 增强失败：{str(exc)}")

    response_stats = {
        "width": stats["width"],
        "height": stats["height"],
        "mode": stats.get("mode", options.mode),
        "path_count": stats["path_count"],
        "contour_count": stats["contour_count"],
        "removed_small_contours": stats.get("removed_small_contours", 0),
        "removed_small_holes": stats.get("removed_small_holes", 0),
    }
    if is_color_mode:
        response_stats.update(
            {
                "color_count": stats.get("color_count", 0),
                "colors": stats.get("colors", []),
                "color_tolerance": stats.get("color_tolerance", options.color_tolerance),
            }
        )
    print_settings = stats.get("print_settings", {})
    download_filenames = build_download_filenames(original_filename, task_id)

    response = {
        "id": task_id,
        "task_id": task_id,
        "original_filename": original_filename,
        "created_at": asset["created_at"],
        "updated_at": now,
        "status": "success",
        "original_url": f"/static/originals/{original_path.name}",
        "processed_url": f"/static/processed/{task_id}/processed.png",
        "svg_url": f"/static/results/{task_id}/result.svg",
        "preview_url": preview_url,
        "png_preview_url": preview_url,
        "pdf_url": pdf_url,
        "cutline_url": previous_task.get("cutline_url") if previous_task else None,
        "ocr_url": previous_task.get("ocr_url") if previous_task else None,
        "ocr_items": previous_task.get("ocr_items", []) if previous_task else [],
        "text_layout_svg_url": previous_task.get("text_layout_svg_url") if previous_task else None,
        "text_layout_pdf_url": previous_task.get("text_layout_pdf_url") if previous_task else None,
        "result_json_url": f"/static/results/{task_id}/result.json",
        "warnings": warnings,
        "image_analysis": image_analysis,
        "width": response_stats["width"],
        "height": response_stats["height"],
        "path_count": response_stats["path_count"],
        "contour_count": response_stats["contour_count"],
        "removed_small_contours": response_stats["removed_small_contours"],
        "stats": response_stats,
        "print_settings": print_settings,
        "download_filenames": download_filenames,
        **metadata,
    }

    try:
        write_task_result(task_id, response)
    except OSError:
        response["warnings"] = [*response["warnings"], RESULT_JSON_FAILURE_WARNING]
        try:
            write_task_result(task_id, response)
        except OSError:
            pass

    if result_json_path.exists():
        response["result_json_url"] = f"/static/results/{task_id}/result.json"
    return response


@router.post("/vectorize/{task_id}")
def vectorize_image(task_id: str, params: VectorizeRequest = Body(default_factory=VectorizeRequest)):
    return _vectorize_task(task_id, params.normalized_options())


@router.post("/vectorize")
def vectorize_image_by_body(params: VectorizeByBodyRequest):
    return _vectorize_task(params.task_id, params.normalized_options())


@router.get("/vectorize/{task_id}/svg")
def download_svg(task_id: str):
    asset = get_asset(task_id)
    if asset is None or not asset["svg_path"]:
        raise HTTPException(status_code=404, detail="SVG has not been generated.")

    svg_path = Path(asset["svg_path"])
    if not svg_path.exists():
        raise HTTPException(status_code=404, detail="SVG file does not exist.")

    filename = build_download_filenames(asset["original_filename"], task_id)["svg"]
    return FileResponse(
        svg_path,
        media_type="image/svg+xml",
        filename=filename,
    )
