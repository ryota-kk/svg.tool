from html import escape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree


def merge_ocr_text_to_svg(
    svg_path: Path,
    ocr_items: list[dict[str, Any]],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """将 OCR 识别的文字作为 <text> 元素合并到现有的 SVG 文件中。"""
    merged_options = {
        "font_family": "Arial, sans-serif",
        "default_font_size": 12,
        "min_confidence": 0.0,
        "text_color": "#000000",
        **(options or {}),
    }

    if not svg_path.exists():
        return {"success": False, "error": f"SVG 文件不存在: {svg_path}", "text_count": 0, "skipped_count": 0}

    try:
        svg_content = svg_path.read_text(encoding="utf-8")
        root = ElementTree.fromstring(svg_content)
    except ElementTree.ParseError as exc:
        return {"success": False, "error": f"SVG 解析失败: {str(exc)}", "text_count": 0, "skipped_count": 0}
    except OSError as exc:
        return {"success": False, "error": f"读取 SVG 文件失败: {str(exc)}", "text_count": 0, "skipped_count": 0}

    svg_namespace = "http://www.w3.org/2000/svg"
    ElementTree.register_namespace("", svg_namespace)
    text_group = ElementTree.Element(f"{{{svg_namespace}}}g", attrib={"id": "ocr-text-layer"})

    text_count = 0
    skipped_count = 0
    min_confidence = float(merged_options["min_confidence"])
    font_family = escape(str(merged_options["font_family"]), quote=True)
    text_color = escape(str(merged_options["text_color"]), quote=True)
    default_font_size = float(merged_options["default_font_size"])

    for item in ocr_items:
        text_content = item.get("text", "").strip()
        if not text_content:
            skipped_count += 1
            continue

        confidence = float(item.get("confidence", 1.0))
        if confidence < min_confidence:
            skipped_count += 1
            continue

        bbox = item.get("bbox", {})
        x = float(bbox.get("x", 0))
        y = float(bbox.get("y", 0))
        font_size = float(item.get("font_size", default_font_size))

        text_element = ElementTree.SubElement(
            text_group,
            f"{{{svg_namespace}}}text",
            attrib={
                "x": str(round(x, 3)),
                "y": str(round(y + font_size * 0.8, 3)),
                "font-family": font_family,
                "font-size": str(round(font_size, 3)),
                "fill": text_color,
            },
        )
        text_element.text = text_content
        text_count += 1

    root.append(text_group)

    try:
        tree = ElementTree.ElementTree(root)
        with svg_path.open("wb") as file:
            tree.write(file, encoding="utf-8", xml_declaration=True, method="xml")
    except OSError as exc:
        return {"success": False, "error": f"写入 SVG 文件失败: {str(exc)}", "text_count": 0, "skipped_count": skipped_count}

    return {"success": True, "text_count": text_count, "skipped_count": skipped_count, "output_path": str(svg_path)}
