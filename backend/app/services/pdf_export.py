from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree


class PdfExportError(ValueError):
    """Raised when SVG to PDF export fails."""


_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def export_svg_to_pdf(svg_path: str | Path, pdf_path: str | Path) -> Path:
    """Export an SVG to PDF, preserving vector paths when possible.

    CairoSVG is used when the native Cairo runtime is available. On Windows
    development machines where Cairo is often missing, a small internal vector
    fallback writes the path geometry directly into a PDF content stream.
    """

    source = Path(svg_path)
    target = Path(pdf_path)

    if not source.exists():
        raise PdfExportError(f"SVG file does not exist: {source}")
    if source.stat().st_size == 0:
        raise PdfExportError(f"SVG file is empty: {source}")

    target.parent.mkdir(parents=True, exist_ok=True)

    cairo_error: Exception | None = None
    try:
        import cairosvg

        cairosvg.svg2pdf(url=str(source), write_to=str(target))
        validate_pdf_output(target)
        return target
    except Exception as exc:  # pragma: no cover - depends on native Cairo runtime
        cairo_error = exc

    try:
        _export_svg_to_pdf_fallback(source, target)
        validate_pdf_output(target)
        return target
    except Exception as exc:
        raise PdfExportError(
            f"Failed to export SVG to PDF. CairoSVG error: {cairo_error}; fallback error: {exc}"
        ) from exc


def validate_pdf_output(pdf_path: str | Path) -> dict:
    path = Path(pdf_path)
    if not path.exists():
        raise PdfExportError(f"PDF file does not exist: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise PdfExportError(f"PDF file is empty: {path}")

    header = path.read_bytes()[:5]
    if header != b"%PDF-":
        raise PdfExportError(f"PDF file is invalid: {path}")

    return {"path": str(path), "size_bytes": size}


def _export_svg_to_pdf_fallback(svg_path: Path, pdf_path: Path) -> None:
    root = ElementTree.parse(svg_path).getroot()
    page_width, page_height, viewbox_width, viewbox_height = _read_svg_size(root)
    paths = []
    for path_data, translate_x, translate_y, fill in _iter_path_data(root):
        pdf_commands = _path_to_pdf_commands(path_data, viewbox_height, translate_x, translate_y)
        if pdf_commands:
            paths.append((_svg_color_to_pdf(fill), pdf_commands))
    if not paths:
        text_entries = list(_iter_text_data(root))
        if text_entries:
            _export_text_svg_to_pdf_fallback(pdf_path, page_width, page_height, viewbox_width, viewbox_height, text_entries)
            return
        raise PdfExportError("SVG contains no path or text data for PDF export.")

    scale_x = page_width / viewbox_width
    scale_y = page_height / viewbox_height
    content = "\n".join(
        [
            "q",
            f"{_fmt(scale_x)} 0 0 {_fmt(scale_y)} 0 0 cm",
            *[f"{color}\n{path}" for color, path in paths],
            "Q",
        ]
    )
    _write_minimal_pdf(pdf_path, page_width, page_height, content)


def _export_text_svg_to_pdf_fallback(
    pdf_path: Path,
    page_width: float,
    page_height: float,
    viewbox_width: float,
    viewbox_height: float,
    text_entries: list[tuple[str, float, float, float, str]],
) -> None:
    scale_x = page_width / viewbox_width
    scale_y = page_height / viewbox_height
    commands = ["q", f"{_fmt(scale_x)} 0 0 {_fmt(scale_y)} 0 0 cm", "BT"]
    for text, x, y, font_size, fill in text_entries:
        commands.extend(
            [
                _svg_color_to_pdf(fill),
                f"/F1 {_fmt(font_size)} Tf",
                f"1 0 0 1 {_fmt(x)} {_fmt(viewbox_height - y)} Tm",
                f"{_pdf_text_literal(text)} Tj",
            ]
        )
    commands.extend(["ET", "Q"])
    _write_minimal_text_pdf(pdf_path, page_width, page_height, "\n".join(commands))


def _iter_path_data(
    root: ElementTree.Element,
    translate_x: float = 0.0,
    translate_y: float = 0.0,
    fill: str = "#000000",
):
    next_x, next_y = _parse_translate(root.attrib.get("transform"), translate_x, translate_y)
    next_fill = root.attrib.get("fill", fill)
    if root.tag.endswith("path"):
        yield root.attrib.get("d", ""), next_x, next_y, root.attrib.get("fill", next_fill)
    for child in list(root):
        yield from _iter_path_data(child, next_x, next_y, next_fill)


def _iter_text_data(
    root: ElementTree.Element,
    translate_x: float = 0.0,
    translate_y: float = 0.0,
    fill: str = "#000000",
    font_size: float = 16.0,
):
    next_x, next_y = _parse_translate(root.attrib.get("transform"), translate_x, translate_y)
    next_fill = root.attrib.get("fill", fill)
    next_font_size = _parse_svg_length(root.attrib.get("font-size"), font_size) or font_size
    if root.tag.endswith("text"):
        text = "".join(root.itertext()).strip()
        if text:
            x = _parse_svg_length(root.attrib.get("x"), 0) or 0
            y = _parse_svg_length(root.attrib.get("y"), 0) or 0
            text_fill = root.attrib.get("fill", next_fill)
            text_size = _parse_svg_length(root.attrib.get("font-size"), next_font_size) or next_font_size
            yield text, x + next_x, y + next_y, text_size, text_fill
    for child in list(root):
        yield from _iter_text_data(child, next_x, next_y, next_fill, next_font_size)


def _read_svg_size(root: ElementTree.Element) -> tuple[float, float, float, float]:
    view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    view_width = view_height = None
    if view_box:
        parts = [float(part) for part in re.split(r"[\s,]+", view_box.strip()) if part]
        if len(parts) == 4:
            view_width, view_height = parts[2], parts[3]

    width = _parse_svg_length(root.attrib.get("width"), view_width)
    height = _parse_svg_length(root.attrib.get("height"), view_height)
    if not width or not height or not view_width or not view_height or width <= 0 or height <= 0:
        raise PdfExportError("SVG width and height must be greater than 0.")
    return float(width), float(height), float(view_width), float(view_height)


def _parse_svg_length(value: str | None, fallback: float | None) -> float | None:
    if value is None:
        return fallback
    match = re.match(r"\s*([-+]?(?:\d*\.\d+|\d+))", value)
    if not match:
        return fallback
    number = float(match.group(1))
    unit = value[match.end() :].strip().lower()
    if unit.startswith("mm"):
        return number / 25.4 * 72
    if unit.startswith("cm"):
        return number / 2.54 * 72
    if unit.startswith("in"):
        return number * 72
    if unit.startswith("pt"):
        return number
    return number


def _parse_translate(transform: str | None, base_x: float, base_y: float) -> tuple[float, float]:
    if not transform:
        return base_x, base_y
    match = re.search(r"translate\(\s*([-+]?(?:\d*\.\d+|\d+))(?:[\s,]+([-+]?(?:\d*\.\d+|\d+)))?\s*\)", transform)
    if not match:
        return base_x, base_y
    return base_x + float(match.group(1)), base_y + float(match.group(2) or 0)


def _svg_color_to_pdf(fill: str | None) -> str:
    if not fill or fill == "none":
        return "0 0 0 rg"
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", fill.strip())
    if not match:
        return "0 0 0 rg"
    value = match.group(1)
    red = int(value[0:2], 16) / 255
    green = int(value[2:4], 16) / 255
    blue = int(value[4:6], 16) / 255
    return f"{_fmt(red)} {_fmt(green)} {_fmt(blue)} rg"


def _path_to_pdf_commands(path_data: str, height: float, translate_x: float = 0.0, translate_y: float = 0.0) -> str:
    tokens = _PATH_TOKEN_RE.findall(path_data)
    if not tokens:
        return ""

    commands: list[str] = []
    index = 0
    command = ""
    current_x = 0.0
    current_y = 0.0

    def read_number() -> float:
        nonlocal index
        if index >= len(tokens):
            raise PdfExportError("Unexpected end of SVG path data.")
        token = tokens[index]
        if re.match(r"^[A-Za-z]$", token):
            raise PdfExportError("Expected a number in SVG path data.")
        index += 1
        return float(token)

    while index < len(tokens):
        token = tokens[index]
        if re.match(r"^[A-Za-z]$", token):
            command = token
            index += 1

        if command in {"M", "m", "L", "l"}:
            is_move = command in {"M", "m"}
            x = read_number()
            y = read_number()
            if command.islower():
                x += current_x
                y += current_y
            current_x, current_y = x, y
            x += translate_x
            y += translate_y
            pdf_command = "m" if is_move else "l"
            commands.append(f"{_fmt(x)} {_fmt(height - y)} {pdf_command}")
            if is_move:
                command = "l" if command.islower() else "L"
        elif command in {"H", "h"}:
            x = read_number()
            if command.islower():
                x += current_x
            current_x = x
            commands.append(f"{_fmt(current_x + translate_x)} {_fmt(height - (current_y + translate_y))} l")
        elif command in {"V", "v"}:
            y = read_number()
            if command.islower():
                y += current_y
            current_y = y
            commands.append(f"{_fmt(current_x + translate_x)} {_fmt(height - (current_y + translate_y))} l")
        elif command in {"Z", "z"}:
            commands.append("h")
            command = ""
        else:
            raise PdfExportError(f"Unsupported SVG path command for PDF fallback: {command}")

    if not commands:
        return ""
    return "\n".join([*commands, "f*"])


def _write_minimal_pdf(pdf_path: Path, width: float, height: float, content: str) -> None:
    content_bytes = content.encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_fmt(width)} {_fmt(height)}] "
            "/Resources << >> /Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length " + str(len(content_bytes)).encode("ascii") + b" >>\nstream\n" + content_bytes + b"\nendstream",
    ]

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    pdf_path.write_bytes(output)


def _write_minimal_text_pdf(pdf_path: Path, width: float, height: float, content: str) -> None:
    content_bytes = content.encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_fmt(width)} {_fmt(height)}] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length " + str(len(content_bytes)).encode("ascii") + b" >>\nstream\n" + content_bytes + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    pdf_path.write_bytes(output)


def _pdf_text_literal(text: str) -> str:
    safe = text.encode("latin-1", "replace").decode("latin-1")
    safe = safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"({safe})"


def _fmt(value: float) -> str:
    rounded = round(float(value), 3)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")
