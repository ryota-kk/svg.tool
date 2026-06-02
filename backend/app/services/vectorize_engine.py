from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any, Sequence
from xml.etree import ElementTree

import cv2
import numpy as np

from app.services.image_preprocess import ImagePreprocessError, apply_threshold, load_image, to_grayscale
from app.services.print_settings import calculate_output_size


class VectorizeError(ValueError):
    """Raised when a black and white image cannot be vectorized."""


@dataclass
class ContourGroup:
    contour: np.ndarray
    children: list[np.ndarray]


@dataclass
class ContourExtractionResult:
    groups: list[ContourGroup]
    contour_count: int
    removed_small_contours: int
    removed_small_holes: int


DEFAULT_VECTORIZE_OPTIONS = {
    "threshold": 128,
    "min_area": 8,
    "invert": False,
    "smooth": 1.0,
    "mode": "logo_bw",
    "color_count": 6,
    "color_tolerance": 24,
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


def _contour_to_path(contour: np.ndarray) -> str:
    points = contour.reshape(-1, 2)
    if len(points) < 3:
        return ""

    commands = [f"M {int(points[0][0])} {int(points[0][1])}"]
    commands.extend(f"L {int(x)} {int(y)}" for x, y in points[1:])
    commands.append("Z")
    return " ".join(commands)


def _color_to_hex(color: Sequence[int | float]) -> str:
    red, green, blue = [int(np.clip(round(float(channel)), 0, 255)) for channel in color[:3]]
    return f"#{red:02X}{green:02X}{blue:02X}"


def _prepare_rgb_image(image: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if image.ndim == 2:
        rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
        alpha_mask = np.ones(image.shape[:2], dtype=bool)
        return rgb, alpha_mask

    if image.ndim == 3 and image.shape[2] == 3:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        alpha_mask = np.ones(image.shape[:2], dtype=bool)
        return rgb, alpha_mask

    if image.ndim == 3 and image.shape[2] == 4:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGRA2RGB)
        alpha_mask = image[:, :, 3] > 8
        return rgb, alpha_mask

    raise VectorizeError(f"Unsupported image shape for color vectorization: {image.shape}")


def _estimate_background_label(labels: np.ndarray, visible_mask: np.ndarray) -> int | None:
    height, width = labels.shape[:2]
    border = np.zeros((height, width), dtype=bool)
    border[0, :] = True
    border[-1, :] = True
    border[:, 0] = True
    border[:, -1] = True
    border &= visible_mask
    if not np.any(border):
        return None

    border_labels = labels[border]
    values, counts = np.unique(border_labels, return_counts=True)
    if len(values) == 0:
        return None
    return int(values[int(np.argmax(counts))])


def _cluster_image_colors(
    rgb: np.ndarray,
    visible_mask: np.ndarray,
    color_count: int,
    color_tolerance: int,
) -> tuple[np.ndarray, np.ndarray]:
    pixels = rgb[visible_mask].reshape(-1, 3)
    if pixels.size == 0:
        raise VectorizeError("No visible pixels were found for color vectorization.")

    requested_count = int(np.clip(color_count, 2, 16))
    tolerance = max(int(color_tolerance), 0)
    unique_pixels = np.unique(pixels, axis=0)
    initial_count = min(requested_count, len(unique_pixels))
    if initial_count < 1:
        raise VectorizeError("No colors were found for color vectorization.")

    if len(unique_pixels) <= requested_count:
        centers = unique_pixels.astype(np.float32)
    else:
        data = pixels.astype(np.float32)
        if len(data) > 80000:
            sample_indices = np.linspace(0, len(data) - 1, 80000).astype(np.int64)
            data = data[sample_indices]
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 1.0)
        _compactness, _labels, centers = cv2.kmeans(
            data,
            initial_count,
            None,
            criteria,
            3,
            cv2.KMEANS_PP_CENTERS,
        )

    flat_rgb = rgb.reshape(-1, 3).astype(np.float32)
    distances = np.linalg.norm(flat_rgb[:, None, :] - centers[None, :, :], axis=2)
    initial_labels = np.argmin(distances, axis=1).reshape(rgb.shape[:2])

    visible_initial_labels = initial_labels[visible_mask]
    values, counts = np.unique(visible_initial_labels, return_counts=True)
    weighted_centers: list[tuple[np.ndarray, int, list[int]]] = []
    for value, count in sorted(zip(values, counts), key=lambda item: int(item[1]), reverse=True):
        center = centers[int(value)].astype(np.float64)
        merged = False
        if tolerance > 0:
            for index, (existing_center, existing_count, source_labels) in enumerate(weighted_centers):
                if float(np.linalg.norm(center - existing_center)) <= tolerance:
                    new_count = existing_count + int(count)
                    weighted_centers[index] = (
                        (existing_center * existing_count + center * int(count)) / new_count,
                        new_count,
                        [*source_labels, int(value)],
                    )
                    merged = True
                    break
        if not merged:
            weighted_centers.append((center, int(count), [int(value)]))

    if not weighted_centers:
        raise VectorizeError("No color layers were generated from the image.")

    label_map: dict[int, int] = {}
    merged_centers = []
    for new_index, (center, _count, source_labels) in enumerate(weighted_centers):
        merged_centers.append(center)
        for source_label in source_labels:
            label_map[source_label] = new_index

    labels = np.zeros(initial_labels.shape, dtype=np.int32)
    for source_label, target_label in label_map.items():
        labels[initial_labels == source_label] = target_label

    return np.array(merged_centers, dtype=np.uint8), labels


def _normalize_contour_groups(contours: Sequence[ContourGroup | np.ndarray]) -> list[ContourGroup]:
    groups: list[ContourGroup] = []
    for contour in contours:
        if isinstance(contour, ContourGroup):
            groups.append(contour)
        else:
            groups.append(ContourGroup(contour=contour, children=[]))
    return groups


def _extract_contour_groups(mask: np.ndarray, min_area: int) -> ContourExtractionResult:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hierarchy is None:
        return ContourExtractionResult(groups=[], contour_count=0, removed_small_contours=0, removed_small_holes=0)

    hierarchy_rows = hierarchy[0]
    groups: list[ContourGroup] = []
    removed_small_contours = 0
    removed_small_holes = 0
    retained_contours = 0

    for index, contour in enumerate(contours):
        parent_index = hierarchy_rows[index][3]
        area = cv2.contourArea(contour)
        if parent_index != -1:
            continue
        if area < min_area:
            removed_small_contours += 1
            continue

        retained_contours += 1

        children: list[np.ndarray] = []
        child_index = hierarchy_rows[index][2]
        while child_index != -1:
            child = contours[child_index]
            if cv2.contourArea(child) >= min_area:
                children.append(child)
                retained_contours += 1
            else:
                removed_small_holes += 1
            child_index = hierarchy_rows[child_index][0]

        groups.append(ContourGroup(contour=contour, children=children))

    return ContourExtractionResult(
        groups=groups,
        contour_count=retained_contours,
        removed_small_contours=removed_small_contours + removed_small_holes,
        removed_small_holes=removed_small_holes,
    )


def simplify_contours(contours: Sequence[ContourGroup | np.ndarray], smooth: float = 1.0) -> list[ContourGroup]:
    try:
        smooth_value = max(float(smooth), 0.0)
    except (TypeError, ValueError) as exc:
        raise VectorizeError("smooth must be a number.") from exc

    simplified: list[ContourGroup] = []
    for group in _normalize_contour_groups(contours):
        epsilon = smooth_value * 0.002 * cv2.arcLength(group.contour, True)
        contour = cv2.approxPolyDP(group.contour, epsilon, True) if epsilon > 0 else group.contour

        children = []
        for child in group.children:
            child_epsilon = smooth_value * 0.002 * cv2.arcLength(child, True)
            children.append(cv2.approxPolyDP(child, child_epsilon, True) if child_epsilon > 0 else child)

        simplified.append(ContourGroup(contour=contour, children=children))

    return simplified


def generate_svg_from_contours(
    contours: Sequence[ContourGroup | np.ndarray],
    width: int,
    height: int,
    output_svg_path: str | Path,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if width <= 0 or height <= 0:
        raise VectorizeError("SVG width and height must be greater than 0.")

    merged_options = {**DEFAULT_VECTORIZE_OPTIONS, **(options or {})}
    output_path = Path(output_svg_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fill = escape(str(merged_options.get("fill", "#000000")), quote=True)
    print_settings = calculate_output_size(width, height, merged_options)
    padding_px = float(print_settings["padding_px"])
    viewbox_width = print_settings["viewbox_width"]
    viewbox_height = print_settings["viewbox_height"]
    groups = _normalize_contour_groups(contours)
    path_elements: list[str] = []

    for group in groups:
        path_parts = [_contour_to_path(group.contour)]
        path_parts.extend(_contour_to_path(child) for child in group.children)
        path_data = " ".join(part for part in path_parts if part)
        if path_data:
            path_elements.append(
                f'    <path d="{path_data}" fill="{fill}" stroke="none" '
                'fill-rule="evenodd" clip-rule="evenodd"/>'
            )

    if not path_elements:
        raise VectorizeError("No vector paths were generated from the image.")

    paths_markup = "\n".join(path_elements)
    background_markup = ""
    if print_settings["background"] == "white":
        background_markup = (
            '  <g id="background">\n'
            f'    <rect x="0" y="0" width="{_fmt(viewbox_width)}" height="{_fmt(viewbox_height)}" fill="#ffffff"/>\n'
            "  </g>\n"
        )

    vector_transform = f' transform="translate({_fmt(padding_px)} {_fmt(padding_px)})"' if padding_px else ""
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{print_settings["svg_width"]}" '
        f'height="{print_settings["svg_height"]}" viewBox="0 0 {_fmt(viewbox_width)} {_fmt(viewbox_height)}">\n'
        f"{background_markup}"
        f'  <g id="vector-art"{vector_transform}>\n'
        f"{paths_markup}\n"
        "  </g>\n"
        "</svg>\n"
    )

    if "<image" in svg.lower() or "base64" in svg.lower():
        raise VectorizeError("Generated SVG must not embed raster images.")

    output_path.write_text(svg, encoding="utf-8")
    validate_svg_output(output_path)
    return {
        "output_path": str(output_path),
        "width": int(width),
        "height": int(height),
        "path_count": len(path_elements),
        "print_settings": print_settings,
        "warnings": print_settings["warnings"],
    }


def generate_svg_from_color_layers(
    color_layers: Sequence[dict[str, Any]],
    width: int,
    height: int,
    output_svg_path: str | Path,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if width <= 0 or height <= 0:
        raise VectorizeError("SVG width and height must be greater than 0.")

    merged_options = {**DEFAULT_VECTORIZE_OPTIONS, **(options or {})}
    output_path = Path(output_svg_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print_settings = calculate_output_size(width, height, merged_options)
    padding_px = float(print_settings["padding_px"])
    viewbox_width = print_settings["viewbox_width"]
    viewbox_height = print_settings["viewbox_height"]
    layer_markup: list[str] = []
    path_count = 0
    colors: list[str] = []

    for layer_index, layer in enumerate(color_layers, start=1):
        fill = escape(str(layer["fill"]), quote=True)
        groups = _normalize_contour_groups(layer["groups"])
        path_elements: list[str] = []
        for group in groups:
            path_parts = [_contour_to_path(group.contour)]
            path_parts.extend(_contour_to_path(child) for child in group.children)
            path_data = " ".join(part for part in path_parts if part)
            if path_data:
                path_elements.append(
                    f'      <path d="{path_data}" stroke="none" fill-rule="evenodd" clip-rule="evenodd"/>'
                )

        if not path_elements:
            continue

        path_count += len(path_elements)
        colors.append(str(layer["fill"]))
        layer_markup.append(
            f'    <g id="color-layer-{layer_index}" fill="{fill}">\n'
            + "\n".join(path_elements)
            + "\n    </g>"
        )

    if not layer_markup:
        raise VectorizeError("No vector paths were generated from the color image.")

    background_markup = ""
    if print_settings["background"] == "white":
        background_markup = (
            '  <g id="background">\n'
            f'    <rect x="0" y="0" width="{_fmt(viewbox_width)}" height="{_fmt(viewbox_height)}" fill="#ffffff"/>\n'
            "  </g>\n"
        )

    vector_transform = f' transform="translate({_fmt(padding_px)} {_fmt(padding_px)})"' if padding_px else ""
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{print_settings["svg_width"]}" '
        f'height="{print_settings["svg_height"]}" viewBox="0 0 {_fmt(viewbox_width)} {_fmt(viewbox_height)}">\n'
        f"{background_markup}"
        f'  <g id="vector-art"{vector_transform}>\n'
        f"{chr(10).join(layer_markup)}\n"
        "  </g>\n"
        "</svg>\n"
    )

    if "<image" in svg.lower() or "base64" in svg.lower():
        raise VectorizeError("Generated SVG must not embed raster images.")

    output_path.write_text(svg, encoding="utf-8")
    validate_svg_output(output_path)
    return {
        "output_path": str(output_path),
        "width": int(width),
        "height": int(height),
        "path_count": path_count,
        "color_count": len(colors),
        "colors": colors,
        "print_settings": print_settings,
        "warnings": print_settings["warnings"],
    }


def vectorize_bw_to_svg(
    input_path: str | Path,
    output_svg_path: str | Path,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged_options = {**DEFAULT_VECTORIZE_OPTIONS, **(options or {})}
    min_area = int(merged_options.get("min_area", 8))
    if min_area < 1:
        raise VectorizeError("min_area must be greater than 0.")

    try:
        image = load_image(input_path)
        gray = to_grayscale(image)
        binary = apply_threshold(gray, int(merged_options.get("threshold", 128)))
    except ImagePreprocessError as exc:
        raise VectorizeError(str(exc)) from exc

    if merged_options.get("invert", False):
        binary = cv2.bitwise_not(binary)

    mask = (binary == 0).astype(np.uint8) * 255
    height, width = mask.shape[:2]

    try:
        extraction = _extract_contour_groups(mask, min_area)
        contour_groups = simplify_contours(extraction.groups, float(merged_options.get("smooth", 1.0)))
        result = generate_svg_from_contours(contour_groups, width, height, output_svg_path, merged_options)
    except (cv2.error, OSError) as exc:
        raise VectorizeError("Cannot vectorize black and white image.") from exc

    result.update(
        {
            "input_path": str(input_path),
            "contour_count": extraction.contour_count,
            "removed_small_contours": extraction.removed_small_contours,
            "removed_small_holes": extraction.removed_small_holes,
            "mode": merged_options.get("mode", "logo_bw"),
            "print_settings": result["print_settings"],
            "warnings": result.get("warnings", []),
        }
    )
    return result


def vectorize_color_flat_to_svg(
    input_path: str | Path,
    output_svg_path: str | Path,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged_options = {**DEFAULT_VECTORIZE_OPTIONS, **(options or {}), "mode": "color_flat"}
    min_area = int(merged_options.get("min_area", 8))
    if min_area < 1:
        raise VectorizeError("min_area must be greater than 0.")

    color_count = int(np.clip(int(merged_options.get("color_count", 6)), 2, 16))
    color_tolerance = int(np.clip(int(merged_options.get("color_tolerance", 24)), 0, 128))

    try:
        image = load_image(input_path)
        rgb, visible_mask = _prepare_rgb_image(image)
        centers, labels = _cluster_image_colors(rgb, visible_mask, color_count, color_tolerance)
    except (ImagePreprocessError, cv2.error, ValueError) as exc:
        raise VectorizeError(str(exc)) from exc

    height, width = rgb.shape[:2]
    background_label = None
    if merged_options.get("remove_background", True):
        background_color = str(merged_options.get("background_color", "auto")).lower()
        if background_color == "auto":
            background_label = _estimate_background_label(labels, visible_mask)

    color_layers: list[dict[str, Any]] = []
    contour_count = 0
    removed_small_contours = 0
    removed_small_holes = 0

    for label_index, center in enumerate(centers):
        if background_label is not None and label_index == background_label:
            continue

        mask = ((labels == label_index) & visible_mask).astype(np.uint8) * 255
        if int(np.count_nonzero(mask)) < min_area:
            removed_small_contours += 1
            continue

        extraction = _extract_contour_groups(mask, min_area)
        if not extraction.groups:
            removed_small_contours += extraction.removed_small_contours
            continue

        groups = simplify_contours(extraction.groups, float(merged_options.get("smooth", 1.0)))
        color_layers.append({"fill": _color_to_hex(center), "groups": groups})
        contour_count += extraction.contour_count
        removed_small_contours += extraction.removed_small_contours
        removed_small_holes += extraction.removed_small_holes

    try:
        result = generate_svg_from_color_layers(color_layers, width, height, output_svg_path, merged_options)
    except (cv2.error, OSError) as exc:
        raise VectorizeError("Cannot vectorize color image.") from exc

    result.update(
        {
            "input_path": str(input_path),
            "contour_count": contour_count,
            "removed_small_contours": removed_small_contours,
            "removed_small_holes": removed_small_holes,
            "mode": "color_flat",
            "requested_color_count": color_count,
            "color_tolerance": color_tolerance,
            "remove_background": bool(merged_options.get("remove_background", True)),
            "background_label": background_label,
            "print_settings": result["print_settings"],
            "warnings": result.get("warnings", []),
        }
    )
    return result


def image_to_svg(mask: np.ndarray, width: int, height: int) -> str:
    extraction = _extract_contour_groups(mask, int(DEFAULT_VECTORIZE_OPTIONS["min_area"]))
    contour_groups = simplify_contours(extraction.groups, float(DEFAULT_VECTORIZE_OPTIONS["smooth"]))
    path_elements: list[str] = []
    for group in contour_groups:
        path_parts = [_contour_to_path(group.contour)]
        path_parts.extend(_contour_to_path(child) for child in group.children)
        path_data = " ".join(part for part in path_parts if part)
        if path_data:
            path_elements.append(
                f'    <path d="{path_data}" fill="#000000" stroke="none" '
                'fill-rule="evenodd" clip-rule="evenodd"/>'
            )

    paths_markup = "\n".join(path_elements)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width)}" height="{int(height)}" '
        f'viewBox="0 0 {int(width)} {int(height)}">\n'
        '  <g id="vector-art">\n'
        f"{paths_markup}\n"
        "  </g>\n"
        "</svg>\n"
    )


def validate_svg_output(svg_path: str | Path) -> dict[str, Any]:
    path = Path(svg_path)
    if not path.exists():
        raise VectorizeError(f"SVG file does not exist: {path}")
    if path.stat().st_size == 0:
        raise VectorizeError(f"SVG file is empty: {path}")

    svg = path.read_text(encoding="utf-8")
    lowered = svg.lower()
    if "<svg" not in lowered:
        raise VectorizeError("SVG output is missing <svg>.")
    if "<path" not in lowered:
        raise VectorizeError("SVG output is missing <path>.")
    if "viewbox" not in lowered:
        raise VectorizeError("SVG output is missing viewBox.")
    if "<image" in lowered:
        raise VectorizeError("SVG output must not contain <image>.")
    if "base64" in lowered:
        raise VectorizeError("SVG output must not contain base64.")
    if 'id="vector-art"' not in svg:
        raise VectorizeError('SVG output is missing group id="vector-art".')

    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        raise VectorizeError("SVG output is not valid XML.") from exc

    path_count = sum(1 for element in root.iter() if element.tag.endswith("path"))
    if path_count == 0:
        raise VectorizeError("SVG output contains no path elements.")

    return {"path_count": path_count, "size_bytes": path.stat().st_size}


def _fmt(value: float) -> str:
    rounded = round(float(value), 3)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")
