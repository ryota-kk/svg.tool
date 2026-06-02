from pathlib import Path
import re
from xml.etree import ElementTree

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw


def write_png_preview(mask, output_path: Path) -> None:
    array = np.asarray(mask)
    if array.ndim == 2:
        image = Image.fromarray(255 - array).convert("L")
    elif array.ndim == 3 and array.shape[2] == 3:
        image = Image.fromarray(cv2.cvtColor(array, cv2.COLOR_BGR2RGB))
    elif array.ndim == 3 and array.shape[2] == 4:
        image = Image.fromarray(cv2.cvtColor(array, cv2.COLOR_BGRA2RGBA))
    else:
        raise ValueError(f"Unsupported preview image shape: {array.shape}")
    image.save(output_path)


def write_svg_png_preview(svg_path: str | Path, output_path: str | Path) -> None:
    source = Path(svg_path)
    target = Path(output_path)
    if not source.exists():
        raise ValueError(f"SVG file does not exist: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        import cairosvg

        cairosvg.svg2png(url=str(source), write_to=str(target))
    except Exception:
        _render_simple_svg_to_png(source, target)


def _render_simple_svg_to_png(svg_path: Path, output_path: Path) -> None:
    root = ElementTree.parse(svg_path).getroot()
    width, height, _view_width, view_height = _read_svg_canvas(root)
    image = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    _render_node(root, image, view_height)
    image.save(output_path)


def _render_node(
    node: ElementTree.Element,
    image: Image.Image,
    view_height: float,
    fill: str | None = None,
    translate_x: float = 0,
    translate_y: float = 0,
) -> None:
    next_fill = node.attrib.get("fill", fill)
    next_x, next_y = _parse_translate(node.attrib.get("transform"), translate_x, translate_y)

    if node.tag.endswith("rect"):
        rect_fill = _parse_hex_color(next_fill)
        if rect_fill:
            x = float(node.attrib.get("x", 0)) + next_x
            y = float(node.attrib.get("y", 0)) + next_y
            width = float(node.attrib.get("width", image.width))
            height = float(node.attrib.get("height", image.height))
            ImageDraw.Draw(image).rectangle((x, y, x + width, y + height), fill=rect_fill)

    if node.tag.endswith("path"):
        path_fill = _parse_hex_color(next_fill)
        path_data = node.attrib.get("d", "")
        if path_fill and path_data:
            polygons = _path_to_polygons(path_data, next_x, next_y)
            if polygons:
                mask = Image.new("1", image.size, 0)
                for polygon in polygons:
                    submask = Image.new("1", image.size, 0)
                    ImageDraw.Draw(submask).polygon(polygon, fill=1)
                    mask = ImageChops.logical_xor(mask, submask)
                color_layer = Image.new("RGBA", image.size, path_fill)
                image.alpha_composite(Image.composite(color_layer, Image.new("RGBA", image.size, (0, 0, 0, 0)), mask.convert("L")))

    for child in list(node):
        _render_node(child, image, view_height, next_fill, next_x, next_y)


def _path_to_polygons(path_data: str, translate_x: float, translate_y: float) -> list[list[tuple[float, float]]]:
    tokens = re.findall(r"[MmLlZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", path_data)
    polygons: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    index = 0
    command = ""
    current_x = 0.0
    current_y = 0.0

    def read_number() -> float:
        nonlocal index
        value = float(tokens[index])
        index += 1
        return value

    while index < len(tokens):
        token = tokens[index]
        if re.fullmatch(r"[A-Za-z]", token):
            command = token
            index += 1

        if command in {"M", "m", "L", "l"}:
            x = read_number()
            y = read_number()
            if command.islower():
                x += current_x
                y += current_y
            current_x, current_y = x, y
            if command in {"M", "m"}:
                if len(current) >= 3:
                    polygons.append(current)
                current = [(x + translate_x, y + translate_y)]
                command = "l" if command.islower() else "L"
            else:
                current.append((x + translate_x, y + translate_y))
        elif command in {"Z", "z"}:
            if len(current) >= 3:
                polygons.append(current)
            current = []
            command = ""
        else:
            break

    if len(current) >= 3:
        polygons.append(current)
    return polygons


def _read_svg_canvas(root: ElementTree.Element) -> tuple[int, int, float, float]:
    view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox") or ""
    parts = [float(part) for part in re.split(r"[\s,]+", view_box.strip()) if part]
    view_width = parts[2] if len(parts) == 4 else _parse_length(root.attrib.get("width"), 1)
    view_height = parts[3] if len(parts) == 4 else _parse_length(root.attrib.get("height"), 1)
    width = max(int(round(view_width)), 1)
    height = max(int(round(view_height)), 1)
    return width, height, view_width, view_height


def _parse_length(value: str | None, fallback: float) -> float:
    if not value:
        return fallback
    match = re.match(r"\s*([-+]?(?:\d*\.\d+|\d+))", value)
    return float(match.group(1)) if match else fallback


def _parse_translate(transform: str | None, base_x: float, base_y: float) -> tuple[float, float]:
    if not transform:
        return base_x, base_y
    match = re.search(r"translate\(\s*([-+]?(?:\d*\.\d+|\d+))(?:[\s,]+([-+]?(?:\d*\.\d+|\d+)))?\s*\)", transform)
    if not match:
        return base_x, base_y
    return base_x + float(match.group(1)), base_y + float(match.group(2) or 0)


def _parse_hex_color(value: str | None) -> tuple[int, int, int, int] | None:
    if not value or value == "none":
        return None
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", value.strip())
    if not match:
        return None
    color = match.group(1)
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), 255
