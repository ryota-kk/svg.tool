from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import cv2
import numpy as np

from app.services.image_preprocess import ImagePreprocessError, load_image


class CutlineError(ValueError):
    """Raised when a cutline cannot be generated or validated."""


def extract_largest_contour(image: np.ndarray, options: dict[str, Any] | None = None) -> tuple[np.ndarray, int, int]:
    options = options or {}
    threshold = int(options.get("threshold", 128))
    invert = bool(options.get("invert", False))
    padding_px = max(int(options.get("padding_px", 0)), 0)

    mask = _build_subject_mask(image, threshold, invert)
    if padding_px:
        mask = cv2.copyMakeBorder(mask, padding_px, padding_px, padding_px, padding_px, cv2.BORDER_CONSTANT, value=0)
        kernel_size = max(padding_px * 2 + 1, 3)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        mask = cv2.dilate(mask, kernel, iterations=1)

    contours, _hierarchy = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = [contour for contour in contours if cv2.contourArea(contour) > 4]
    if not contours:
        raise CutlineError("No valid outer contour found for CutContour.")

    largest = max(contours, key=cv2.contourArea)
    height, width = mask.shape[:2]
    return largest, width, height


def contour_to_svg_path(contour: np.ndarray) -> str:
    points = contour.reshape(-1, 2)
    if len(points) < 3:
        raise CutlineError("Contour is too small to create a CutContour path.")

    commands = [f"M {float(points[0][0]):.2f} {float(points[0][1]):.2f}"]
    commands.extend(f"L {float(x):.2f} {float(y):.2f}" for x, y in points[1:])
    commands.append("Z")
    return " ".join(commands)


def generate_cutline_from_image(input_path: str | Path, output_svg_path: str | Path, options: dict[str, Any] | None = None) -> dict[str, Any]:
    options = options or {}
    smooth = max(float(options.get("smooth", 1.0)), 0.0)

    try:
        image = load_image(input_path)
    except ImagePreprocessError as exc:
        raise CutlineError(str(exc)) from exc

    contour, width, height = extract_largest_contour(image, options)
    if smooth > 0:
        epsilon = smooth * 0.8
        contour = cv2.approxPolyDP(contour, epsilon, True)

    path_data = contour_to_svg_path(contour)
    output_svg_path = Path(output_svg_path)
    output_svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg = _build_cutline_svg(path_data, width, height)
    output_svg_path.write_text(svg, encoding="utf-8")
    validate_cutline_svg(output_svg_path)

    return {
        "output_path": str(output_svg_path),
        "width": int(width),
        "height": int(height),
        "point_count": int(len(contour.reshape(-1, 2))),
        "area": float(round(cv2.contourArea(contour), 3)),
    }


def validate_cutline_svg(svg_path: str | Path) -> bool:
    svg_path = Path(svg_path)
    if not svg_path.exists():
        raise CutlineError("CutContour SVG file does not exist.")
    text = svg_path.read_text(encoding="utf-8")
    if not text.strip():
        raise CutlineError("CutContour SVG file is empty.")

    lower = text.lower()
    checks = {
        "<svg": "<svg",
        "<path": "<path",
        "CutContour": "CutContour",
        "viewBox": "viewBox",
    }
    for label, pattern in checks.items():
        if pattern not in text:
            raise CutlineError(f"CutContour SVG is missing {label}.")
    if "<image" in lower:
        raise CutlineError("CutContour SVG must not contain <image>.")
    if "base64" in lower:
        raise CutlineError("CutContour SVG must not contain base64.")

    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise CutlineError("CutContour SVG is not valid XML.") from exc
    if not root.tag.endswith("svg"):
        raise CutlineError("CutContour SVG root must be <svg>.")
    return True


def _build_subject_mask(image: np.ndarray, threshold: int, invert: bool) -> np.ndarray:
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3]
        if np.count_nonzero(alpha) > 0:
            return np.where(alpha > 0, 255, 0).astype(np.uint8)
        image = image[:, :, :3]

    if image.ndim == 2:
        gray = image
        mode = cv2.THRESH_BINARY if invert else cv2.THRESH_BINARY_INV
        _value, mask = cv2.threshold(gray, threshold, 255, mode)
        return _clean_mask(mask)

    if image.ndim != 3:
        raise CutlineError("Unsupported image format for CutContour.")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mode = cv2.THRESH_BINARY if invert else cv2.THRESH_BINARY_INV
    _value, gray_mask = cv2.threshold(gray, threshold, 255, mode)

    background = _estimate_background_color(image)
    color_distance = np.linalg.norm(image.astype(np.int16) - background.astype(np.int16), axis=2)
    color_mask = np.where(color_distance > 18, 255, 0).astype(np.uint8)
    mask = cv2.bitwise_or(gray_mask, color_mask)
    return _clean_mask(mask)


def _estimate_background_color(image: np.ndarray) -> np.ndarray:
    border = np.concatenate([image[0, :, :], image[-1, :, :], image[:, 0, :], image[:, -1, :]], axis=0)
    return np.median(border, axis=0).astype(np.uint8)


def _clean_mask(mask: np.ndarray) -> np.ndarray:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)
    return mask


def _build_cutline_svg(path_data: str, width: int, height: int) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}px" height="{height}px" viewBox="0 0 {width} {height}">\n'
        '  <g id="cutline-layer">\n'
        f'    <path id="CutContour" name="CutContour" d="{path_data}" fill="none" stroke="#FF00FF" stroke-width="1"/>\n'
        "  </g>\n"
        "</svg>\n"
    )
