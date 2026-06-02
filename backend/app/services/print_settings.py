from __future__ import annotations

from typing import Any


MM_PER_INCH = 25.4
DEFAULT_DPI = 300


class PrintSettingsError(ValueError):
    """Raised when print size options are invalid."""


DEFAULT_PRINT_OPTIONS = {
    "output_unit": "px",
    "output_width_mm": None,
    "output_height_mm": None,
    "dpi": DEFAULT_DPI,
    "preserve_aspect_ratio": True,
    "canvas_padding_mm": 0,
    "background": "transparent",
}


def calculate_output_size(width_px: int, height_px: int, options: dict[str, Any] | None = None) -> dict[str, Any]:
    if width_px <= 0 or height_px <= 0:
        raise PrintSettingsError("width_px and height_px must be greater than 0.")

    merged = {**DEFAULT_PRINT_OPTIONS, **(options or {})}
    output_unit = str(merged.get("output_unit") or "px").lower()
    if output_unit not in {"px", "mm"}:
        raise PrintSettingsError("output_unit must be px or mm.")

    background = str(merged.get("background") or "transparent").lower()
    if background not in {"transparent", "white"}:
        raise PrintSettingsError("background must be transparent or white.")

    dpi = float(merged.get("dpi") or DEFAULT_DPI)
    if dpi <= 0:
        raise PrintSettingsError("dpi must be greater than 0.")

    preserve_aspect_ratio = bool(merged.get("preserve_aspect_ratio", True))
    padding_mm = max(float(merged.get("canvas_padding_mm") or 0), 0.0)
    requested_width_mm = _optional_float(merged.get("output_width_mm"))
    requested_height_mm = _optional_float(merged.get("output_height_mm"))
    natural_width_mm = px_to_mm(width_px, dpi)
    natural_height_mm = px_to_mm(height_px, dpi)
    aspect = height_px / width_px
    warnings: list[str] = []

    if output_unit == "mm":
        if requested_width_mm is None and requested_height_mm is None:
            content_width_mm = natural_width_mm
            content_height_mm = natural_height_mm
            warnings.append(f"未指定实际尺寸，系统已根据 {int(dpi) if dpi.is_integer() else dpi:g}dpi 自动估算尺寸")
        elif requested_width_mm is not None and requested_height_mm is None:
            content_width_mm = requested_width_mm
            content_height_mm = requested_width_mm * aspect if preserve_aspect_ratio else natural_height_mm
        elif requested_width_mm is None and requested_height_mm is not None:
            content_height_mm = requested_height_mm
            content_width_mm = requested_height_mm / aspect if preserve_aspect_ratio else natural_width_mm
        else:
            content_width_mm = requested_width_mm
            if preserve_aspect_ratio:
                expected_height_mm = requested_width_mm * aspect
                content_height_mm = expected_height_mm
                if abs(expected_height_mm - requested_height_mm) > 0.01:
                    warnings.append("已按宽度和保持比例自动修正输出高度")
            else:
                content_height_mm = requested_height_mm
                if _aspect_changed(width_px, height_px, content_width_mm, content_height_mm):
                    warnings.append("当前设置可能导致图形拉伸变形")
    else:
        content_width_mm = natural_width_mm
        content_height_mm = natural_height_mm

    canvas_width_mm = content_width_mm + padding_mm * 2
    canvas_height_mm = content_height_mm + padding_mm * 2
    content_width_px = float(width_px)
    content_height_px = float(height_px)
    padding_px = mm_to_px(padding_mm, dpi)
    viewbox_width = content_width_px + padding_px * 2
    viewbox_height = content_height_px + padding_px * 2

    if padding_mm > 20:
        warnings.append("画板边距较大，请确认是否符合印前要求")

    if output_unit == "mm" and max(canvas_width_mm, canvas_height_mm) > max(natural_width_mm, natural_height_mm) * 2:
        if min(width_px, height_px) < 300:
            warnings.append("原图分辨率较低，放大到当前尺寸后边缘可能有锯齿")

    svg_width = f"{_fmt(canvas_width_mm)}mm" if output_unit == "mm" else f"{_fmt(viewbox_width)}px"
    svg_height = f"{_fmt(canvas_height_mm)}mm" if output_unit == "mm" else f"{_fmt(viewbox_height)}px"

    return {
        "output_unit": output_unit,
        "width_px": int(round(viewbox_width)),
        "height_px": int(round(viewbox_height)),
        "content_width_px": int(width_px),
        "content_height_px": int(height_px),
        "padding_px": padding_px,
        "width_mm": round(canvas_width_mm, 3),
        "height_mm": round(canvas_height_mm, 3),
        "content_width_mm": round(content_width_mm, 3),
        "content_height_mm": round(content_height_mm, 3),
        "viewbox_width": round(viewbox_width, 3),
        "viewbox_height": round(viewbox_height, 3),
        "svg_width": svg_width,
        "svg_height": svg_height,
        "dpi": int(dpi) if dpi.is_integer() else dpi,
        "canvas_padding_mm": round(padding_mm, 3),
        "background": background,
        "preserve_aspect_ratio": preserve_aspect_ratio,
        "warnings": warnings,
    }


def px_to_mm(px: float, dpi: float) -> float:
    return float(px) / float(dpi) * MM_PER_INCH


def mm_to_px(mm: float, dpi: float) -> float:
    return float(mm) / MM_PER_INCH * float(dpi)


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    number = float(value)
    if number <= 0:
        return None
    return number


def _aspect_changed(width_px: int, height_px: int, width_mm: float, height_mm: float) -> bool:
    original = width_px / height_px
    requested = width_mm / height_mm
    return abs(original - requested) / original > 0.01


def _fmt(value: float) -> str:
    rounded = round(float(value), 3)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")
