from pathlib import Path

import pytest

from app.services.pdf_export import PdfExportError, export_svg_to_pdf, validate_pdf_output


def write_simple_svg(path: Path) -> Path:
    path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80" viewBox="0 0 100 80">
  <g id="vector-art">
    <path d="M 10 10 L 90 10 L 90 70 L 10 70 Z" fill="#000000" stroke="none"/>
  </g>
</svg>
""",
        encoding="utf-8",
    )
    return path


def test_export_svg_to_pdf_generates_valid_pdf(tmp_path):
    svg_path = write_simple_svg(tmp_path / "result.svg")
    pdf_path = tmp_path / "result.pdf"

    result = export_svg_to_pdf(svg_path, pdf_path)
    validation = validate_pdf_output(pdf_path)

    assert result == pdf_path
    assert pdf_path.exists()
    assert validation["size_bytes"] > 0
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_validate_pdf_output_rejects_empty_or_invalid_pdf(tmp_path):
    pdf_path = tmp_path / "bad.pdf"
    pdf_path.write_bytes(b"not pdf")

    with pytest.raises(PdfExportError, match="invalid"):
        validate_pdf_output(pdf_path)


def test_export_svg_to_pdf_accepts_mm_sized_svg(tmp_path):
    svg_path = tmp_path / "mm.svg"
    svg_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 600 400">
  <g id="vector-art">
    <path d="M 100 100 L 500 100 L 500 300 L 100 300 Z" fill="#000000" stroke="none"/>
  </g>
</svg>
""",
        encoding="utf-8",
    )
    pdf_path = tmp_path / "mm.pdf"

    export_svg_to_pdf(svg_path, pdf_path)

    assert pdf_path.exists()
    assert pdf_path.read_bytes().startswith(b"%PDF-")
