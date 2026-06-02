from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services.image_preprocess import ImagePreprocessError, apply_threshold, load_image, to_grayscale

LOW_RESOLUTION_LIMIT = 300


def _default_options() -> dict[str, Any]:
    return {
        "mode": "logo_bw",
        "threshold": 128,
        "min_area": 8,
        "smooth": 1.0,
        "auto_crop": True,
        "denoise": True,
        "invert": False,
        "upscale_factor": 1,
        "color_preset": "standard_color_logo",
        "color_count": 6,
        "color_tolerance": 24,
        "remove_background": True,
        "background_color": "auto",
    }


def _color_metrics(image: np.ndarray) -> dict[str, Any]:
    if image.ndim == 2:
        rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    elif image.ndim == 3 and image.shape[2] == 4:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGRA2RGB)
    elif image.ndim == 3 and image.shape[2] == 3:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    else:
        return {
            "estimated_color_count": 1,
            "is_grayscale": True,
            "is_flat_color": True,
            "is_photo_like": False,
            "is_gradient_like": False,
            "saturation_mean": 0,
        }

    height, width = rgb.shape[:2]
    sample = rgb[:: max(height // 180, 1), :: max(width // 180, 1)].reshape(-1, 3)
    channel_spread = np.max(sample, axis=1) - np.min(sample, axis=1)
    is_grayscale = bool(float(np.mean(channel_spread)) < 6 and float(np.percentile(channel_spread, 95)) < 15)

    quantized = (sample // 32).astype(np.uint8)
    estimated_color_count = int(np.unique(quantized, axis=0).shape[0])
    hsv = cv2.cvtColor(sample.reshape(-1, 1, 3), cv2.COLOR_RGB2HSV).reshape(-1, 3)
    saturation_mean = float(np.mean(hsv[:, 1]))
    saturation_std = float(np.std(hsv[:, 1]))

    is_flat_color = bool(not is_grayscale and estimated_color_count <= 24 and saturation_mean > 20)
    is_photo_like = bool(not is_grayscale and estimated_color_count > 55 and saturation_std > 20)
    is_gradient_like = bool(not is_grayscale and 28 <= estimated_color_count <= 80 and saturation_mean > 15)

    return {
        "estimated_color_count": estimated_color_count,
        "is_grayscale": is_grayscale,
        "is_flat_color": is_flat_color,
        "is_photo_like": is_photo_like,
        "is_gradient_like": is_gradient_like,
        "saturation_mean": round(saturation_mean, 3),
    }


def analyze_image_quality(image_path: str | Path) -> dict[str, Any]:
    image = load_image(image_path)
    gray = to_grayscale(image)
    color_analysis = _color_metrics(image)
    height, width = gray.shape[:2]
    total_pixels = max(width * height, 1)
    min_side = min(width, height)

    resolution_level = "high"
    if min_side < LOW_RESOLUTION_LIMIT:
        resolution_level = "low"
    elif min_side < 700:
        resolution_level = "medium"

    is_low_resolution = resolution_level == "low"
    warnings: list[str] = []
    suggested_options = _default_options()

    if is_low_resolution:
        warnings.append("图片分辨率较低，生成 SVG 后边缘可能有锯齿")
        suggested_options["upscale_factor"] = 2
        suggested_options["smooth"] = 0.7

    mean_gray = float(np.mean(gray))
    if mean_gray < 105 and color_analysis["is_grayscale"]:
        suggested_options["invert"] = True
        warnings.append("图片可能是黑底白图，建议尝试反色")

    edges = cv2.Canny(gray, 80, 180)
    edge_density = float(np.count_nonzero(edges)) / total_pixels
    binary = apply_threshold(gray, 128)
    foreground = (binary == 0).astype(np.uint8)
    binary_bool = foreground.astype(bool)
    transition_x = float(np.count_nonzero(binary_bool[:, 1:] != binary_bool[:, :-1])) / total_pixels
    transition_y = float(np.count_nonzero(binary_bool[1:, :] != binary_bool[:-1, :])) / total_pixels
    component_count, _labels, stats, _centers = cv2.connectedComponentsWithStats(foreground, 8)

    small_components = 0
    medium_components = 0
    foreground_area = 0
    for label in range(1, component_count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        foreground_area += area
        if area <= 48:
            small_components += 1
        elif area <= 240:
            medium_components += 1

    contour_count = max(component_count - 1, 0)
    foreground_ratio = foreground_area / total_pixels
    small_detail_score = small_components + medium_components * 0.35
    has_many_small_details = small_components >= 25 or small_detail_score >= 35 or (
        contour_count >= 50 and edge_density > 0.04
    )
    likely_text_heavy = has_many_small_details and (contour_count >= 35 or edge_density > 0.06)

    sampled = gray[:: max(height // 120, 1), :: max(width // 120, 1)]
    unique_gray_levels = int(np.unique(sampled).size)
    likely_photo_or_texture = bool(
        color_analysis["is_photo_like"]
        or (color_analysis["estimated_color_count"] > 55 and unique_gray_levels > 90 and edge_density > 0.055)
    )
    likely_gradient = bool(color_analysis["is_gradient_like"] and unique_gray_levels > 80 and edge_density < 0.08)
    likely_code = bool(
        color_analysis["is_grayscale"]
        and foreground_ratio > 0.08
        and (transition_x + transition_y > 0.06 or contour_count > 45)
    )
    likely_complex_texture = bool(
        not color_analysis["is_grayscale"]
        and (edge_density > 0.12 or contour_count > 120 or small_components > 80)
    )

    estimated_detail_level = "simple"
    if has_many_small_details or edge_density > 0.08 or contour_count > 30:
        estimated_detail_level = "complex"
    elif edge_density > 0.03 or contour_count > 8:
        estimated_detail_level = "medium"

    recommended_use = "good"
    recommended_mode = "logo_bw"
    reason = "检测到黑白或接近黑白图形，适合黑白 Logo / 图标矢量化"

    if color_analysis["is_grayscale"]:
        suggested_options["mode"] = "logo_bw"
    elif likely_photo_or_texture or likely_gradient or likely_complex_texture:
        recommended_mode = "keep_bitmap"
        recommended_use = "not_recommended"
        reason = "检测到颜色、纹理或细碎结构较复杂，当前彩色扁平矢量化会把渐变和纹理近似为色块"
        warnings.append("该图片颜色和纹理较复杂，不适合当前彩色扁平矢量化模式")
    elif color_analysis["is_flat_color"] and color_analysis["estimated_color_count"] <= 12:
        recommended_mode = "color_flat"
        reason = "检测到少量主色且边缘较清晰，适合彩色扁平矢量化"
        suggested_options.update(
            {
                "mode": "color_flat",
                "grayscale": False,
                "color_preset": "standard_color_logo",
                "color_count": min(max(color_analysis["estimated_color_count"], 4), 8),
                "color_tolerance": 24,
                "remove_background": True,
            }
        )
    elif color_analysis["estimated_color_count"] <= 32 and edge_density <= 0.12:
        recommended_mode = "color_flat"
        recommended_use = "caution"
        reason = "检测到颜色数量偏多但边缘仍较清晰，可尝试彩色模式并人工复查"
        suggested_options.update(
            {
                "mode": "color_flat",
                "grayscale": False,
                "color_preset": "detailed_color_icon",
                "color_count": min(max(color_analysis["estimated_color_count"], 8), 12),
                "color_tolerance": 16,
                "min_area": 4,
                "smooth": 0.6,
                "remove_background": True,
            }
        )
        warnings.append("图片颜色数量较多，建议生成后人工检查颜色分层和路径数量")

    if is_low_resolution and recommended_use == "good":
        recommended_use = "caution"
    if is_low_resolution and recommended_mode == "color_flat":
        suggested_options["color_preset"] = "low_res_color_safe"
        suggested_options["color_tolerance"] = min(int(suggested_options.get("color_tolerance", 24)), 16)
        suggested_options["min_area"] = min(int(suggested_options.get("min_area", 8)), 4)
        suggested_options["smooth"] = min(float(suggested_options.get("smooth", 1.0)), 0.5)

    if has_many_small_details:
        recommended_use = "caution" if recommended_use == "good" else recommended_use
        warnings.append("图片包含较多细小文字或细节，自动矢量化后可能边缘粗糙")
        suggested_options["min_area"] = min(int(suggested_options.get("min_area", 8)), 4)
        suggested_options["smooth"] = min(float(suggested_options.get("smooth", 1.0)), 0.5)

    if likely_text_heavy:
        warnings.append("细小文字不建议自动描摹，建议后续使用 OCR + 重新排版方式处理")

    if likely_code:
        recommended_mode = "keep_bitmap"
        recommended_use = "not_recommended"
        reason = "检测到类似二维码或条形码的高密度黑白结构，不建议自动描摹"
        warnings.append("二维码、条形码不建议自动矢量化，应后续重新生成")

    return {
        "width": int(width),
        "height": int(height),
        "resolution_level": resolution_level,
        "is_low_resolution": is_low_resolution,
        "estimated_detail_level": estimated_detail_level,
        "has_many_small_details": bool(has_many_small_details),
        "likely_text_heavy": bool(likely_text_heavy),
        "recommended_use": recommended_use,
        "recommended_mode": recommended_mode,
        "reason": reason,
        "color_analysis": color_analysis,
        "warnings": warnings,
        "suggested_options": suggested_options,
        "metrics": {
            "edge_density": round(edge_density, 4),
            "contour_count": int(contour_count),
            "small_components": int(small_components),
            "unique_gray_levels": unique_gray_levels,
            "foreground_ratio": round(foreground_ratio, 4),
            "transition_x": round(transition_x, 4),
            "transition_y": round(transition_y, 4),
        },
    }


def safe_analyze_image_quality(image_path: str | Path) -> dict[str, Any]:
    try:
        return analyze_image_quality(image_path)
    except ImagePreprocessError as exc:
        return {
            "width": None,
            "height": None,
            "resolution_level": "unknown",
            "is_low_resolution": False,
            "estimated_detail_level": "unknown",
            "has_many_small_details": False,
            "likely_text_heavy": False,
            "recommended_use": "caution",
            "recommended_mode": "logo_bw",
            "reason": "图片分析失败，默认建议使用黑白模式并人工确认",
            "color_analysis": {
                "estimated_color_count": 0,
                "is_grayscale": False,
                "is_flat_color": False,
                "is_photo_like": False,
                "is_gradient_like": False,
            },
            "warnings": [f"图片分析失败：{exc}"],
            "suggested_options": _default_options(),
        }
