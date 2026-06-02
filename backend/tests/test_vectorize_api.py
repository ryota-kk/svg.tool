from io import BytesIO
from pathlib import Path
import re
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.api import vectorize as vectorize_api
from app.main import app
from app.utils.config import RESULTS_DIR
from app.utils.database import create_asset


client = TestClient(app)


def make_logo_bytes() -> bytes:
    image = Image.new("RGB", (80, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((24, 20, 56, 60), fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_color_logo_bytes() -> bytes:
    image = Image.new("RGB", (100, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 16, 44, 64), fill="#e53935")
    draw.ellipse((58, 18, 88, 58), fill="#1e88e5")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def image_has_red_and_blue_pixels(path: Path) -> bool:
    image = Image.open(path).convert("RGB")
    pixels = list(image.getdata())
    has_red = any(red > 180 and green < 120 and blue < 120 for red, green, blue in pixels)
    has_blue = any(blue > 150 and red < 120 and green < 160 for red, green, blue in pixels)
    return has_red and has_blue


def svg_fill_colors(svg: str) -> set[str]:
    return {color.upper() for color in re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg)}


def test_vectorize_api_upload_preprocess_and_generate_svg():
    upload = client.post(
        "/api/upload",
        files={"file": ("logo.png", make_logo_bytes(), "image/png")},
    )
    assert upload.status_code == 200
    task_id = upload.json()["task_id"]

    response = client.post(
        f"/api/vectorize/{task_id}",
        json={
            "options": {
                "auto_crop": True,
                "grayscale": True,
                "threshold": 128,
                "denoise": True,
                "min_area": 8,
                "invert": False,
                "smooth": 1.0,
                "output_unit": "mm",
                "output_width_mm": 60,
                "canvas_padding_mm": 2,
                "background": "transparent",
            }
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["task_id"] == task_id
    assert data["status"] == "success"
    assert data["svg_url"] == f"/static/results/{task_id}/result.svg"
    assert data["processed_url"] == f"/static/processed/{task_id}/processed.png"
    assert data["preview_url"] == f"/static/results/{task_id}/preview.png"
    assert data["png_preview_url"] == f"/static/results/{task_id}/preview.png"
    assert data["pdf_url"] == f"/static/results/{task_id}/result.pdf"
    assert data["print_settings"]["output_unit"] == "mm"
    assert data["print_settings"]["width_mm"] == 64
    assert data["print_settings"]["canvas_padding_mm"] == 2
    assert isinstance(data["warnings"], list)
    assert "image_analysis" in data
    assert data["stats"]["width"] == data["width"]
    assert data["stats"]["height"] == data["height"]
    assert data["stats"]["path_count"] == data["path_count"]
    assert "removed_small_contours" in data["stats"]

    svg_path = RESULTS_DIR / task_id / "result.svg"
    assert svg_path.exists()
    svg = svg_path.read_text(encoding="utf-8")
    assert "<path" in svg
    assert "<image" not in svg
    assert "base64" not in svg
    assert "viewBox" in svg

    svg_response = client.get(data["svg_url"])
    assert svg_response.status_code == 200
    preview_response = client.get(data["preview_url"])
    assert preview_response.status_code == 200
    pdf_response = client.get(data["pdf_url"])
    assert pdf_response.status_code == 200
    assert pdf_response.content.startswith(b"%PDF-")


def test_vectorize_api_rejects_unknown_task_id():
    response = client.post(f"/api/vectorize/{uuid4()}", json={"options": {}})

    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found."


def test_vectorize_api_color_flat_generates_color_svg_pdf_and_preview():
    upload = client.post(
        "/api/upload",
        files={"file": ("color-logo.png", make_color_logo_bytes(), "image/png")},
    )
    assert upload.status_code == 200
    task_id = upload.json()["task_id"]

    response = client.post(
        f"/api/vectorize/{task_id}",
        json={
            "options": {
                "mode": "color_flat",
                "color_count": 4,
                "color_tolerance": 24,
                "remove_background": True,
                "min_area": 8,
                "smooth": 1.0,
            }
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["svg_url"] == f"/static/results/{task_id}/result.svg"
    assert data["preview_url"] == f"/static/results/{task_id}/preview.png"
    assert data["pdf_url"] == f"/static/results/{task_id}/result.pdf"
    assert data["stats"]["mode"] == "color_flat"
    assert data["stats"]["color_count"] >= 2
    assert len(data["stats"]["colors"]) >= 2
    def close_to(target):
        target_rgb = tuple(int(target[index : index + 2], 16) for index in (0, 2, 4))
        for color in data["stats"]["colors"]:
            rgb = tuple(int(color.lstrip("#")[index : index + 2], 16) for index in (0, 2, 4))
            if sum(abs(a - b) for a, b in zip(rgb, target_rgb)) <= 40:
                return True
        return False

    assert close_to("E53935")
    assert close_to("1E88E5")

    svg_path = RESULTS_DIR / task_id / "result.svg"
    svg = svg_path.read_text(encoding="utf-8")
    fills = svg_fill_colors(svg)
    assert 'id="color-layer-' in svg
    assert len(fills) >= 2
    assert fills - {"#000000", "#FFFFFF"}
    assert "<path" in svg
    assert "<image" not in svg
    assert "base64" not in svg
    preview_response = client.get(data["preview_url"])
    assert preview_response.status_code == 200
    assert image_has_red_and_blue_pixels(RESULTS_DIR / task_id / "preview.png")
    pdf_response = client.get(data["pdf_url"])
    assert pdf_response.status_code == 200
    assert pdf_response.content.startswith(b"%PDF-")


def test_color_flat_mode_bypasses_bw_preprocess_and_receives_color_options(monkeypatch, tmp_path):
    task_id = str(uuid4())
    original_path = tmp_path / "color-logo.png"
    original_path.write_bytes(make_color_logo_bytes())
    create_asset(task_id, "color-logo.png", str(original_path))
    captured = {}

    def fail_bw_preprocess(*args, **kwargs):
        raise AssertionError("color_flat must not call preprocess_image")

    def fake_prepare_color(input_path, output_path, options):
        captured["prepare_color"] = options
        processed_path = Path(output_path)
        processed_path.parent.mkdir(parents=True, exist_ok=True)
        Image.open(input_path).save(processed_path)
        return SimpleNamespace(
            output_path=processed_path,
            image=np.array(Image.open(processed_path).convert("RGB"))[:, :, ::-1],
            mask=np.zeros((80, 100), dtype=np.uint8),
            width=100,
            height=80,
        )

    def fake_color_vectorize(input_path, output_path, options):
        captured["vectorize"] = options
        svg_path = Path(output_path)
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(
            (
                '<svg width="100px" height="80px" viewBox="0 0 100 80">'
                '<g id="vector-art">'
                '<g id="color-layer-1" fill="#E53935"><path d="M 10 10 L 40 10 L 40 40 L 10 40 Z"/></g>'
                '<g id="color-layer-2" fill="#1E88E5"><path d="M 60 20 L 80 20 L 80 50 L 60 50 Z"/></g>'
                "</g></svg>"
            ),
            encoding="utf-8",
        )
        return {
            "width": 100,
            "height": 80,
            "mode": "color_flat",
            "path_count": 2,
            "contour_count": 2,
            "removed_small_contours": 0,
            "removed_small_holes": 0,
            "color_count": 2,
            "colors": ["#E53935", "#1E88E5"],
            "color_tolerance": 24,
            "print_settings": {"warnings": []},
            "warnings": [],
        }

    monkeypatch.setattr(vectorize_api, "preprocess_image", fail_bw_preprocess)
    monkeypatch.setattr(vectorize_api, "prepare_color_image", fake_prepare_color)
    monkeypatch.setattr(vectorize_api, "vectorize_color_flat_to_svg", fake_color_vectorize)

    response = client.post(
        f"/api/vectorize/{task_id}",
        json={"options": {"mode": "color_flat", "color_count": 4, "color_tolerance": 24, "remove_background": True}},
    )
    data = response.json()

    assert response.status_code == 200
    assert captured["prepare_color"]["auto_crop"] is True
    assert "grayscale" not in captured["prepare_color"]
    assert "threshold" not in captured["prepare_color"]
    assert captured["vectorize"]["mode"] == "color_flat"
    assert captured["vectorize"]["color_count"] == 4
    assert data["stats"]["mode"] == "color_flat"
    assert data["stats"]["colors"] == ["#E53935", "#1E88E5"]


def test_vectorize_api_reports_missing_original_file(tmp_path):
    task_id = str(uuid4())
    create_asset(task_id, "missing.png", str(tmp_path / "missing.png"))

    response = client.post(f"/api/vectorize/{task_id}", json={"options": {}})

    assert response.status_code == 400
    assert response.json()["detail"] == "Original image file does not exist."


def test_vectorize_api_reports_corrupt_original_file(tmp_path):
    task_id = str(uuid4())
    corrupt_path = tmp_path / "corrupt.png"
    corrupt_path.write_bytes(b"not an image")
    create_asset(task_id, "corrupt.png", str(corrupt_path))

    response = client.post(f"/api/vectorize/{task_id}", json={"options": {}})

    assert response.status_code == 400
    assert "Cannot load image" in response.json()["detail"]


def test_vectorize_api_accepts_and_passes_options(monkeypatch, tmp_path):
    task_id = str(uuid4())
    original_path = tmp_path / "logo.png"
    original_path.write_bytes(make_logo_bytes())
    create_asset(task_id, "logo.png", str(original_path))
    captured = {}

    def fake_preprocess(input_path, output_path, options):
        captured["preprocess"] = options
        processed_path = Path(output_path)
        processed_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("L", (10, 10), 255).save(processed_path)
        return SimpleNamespace(
            output_path=processed_path,
            mask=np.zeros((10, 10), dtype=np.uint8),
            width=10,
            height=10,
        )

    def fake_vectorize(input_path, output_path, options):
        captured["vectorize"] = options
        svg_path = Path(output_path)
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(
            '<svg width="10" height="10" viewBox="0 0 10 10"><g id="vector-art"><path d="M 1 1 L 9 1 L 9 9 Z" fill="#000000"/></g></svg>',
            encoding="utf-8",
        )
        return {
            "width": 10,
            "height": 10,
            "path_count": 1,
            "contour_count": 1,
            "removed_small_contours": 0,
            "removed_small_holes": 0,
        }

    monkeypatch.setattr(vectorize_api, "preprocess_image", fake_preprocess)
    monkeypatch.setattr(vectorize_api, "vectorize_bw_to_svg", fake_vectorize)

    response = client.post(
        f"/api/vectorize/{task_id}",
        json={
            "options": {
                "threshold": 90,
                "invert": True,
                "min_area": 12,
                "smooth": 2.5,
                "upscale_factor": 2,
                "auto_crop": False,
                "denoise": False,
                "output_unit": "mm",
                "output_width_mm": 60,
                "output_height_mm": 40,
                "dpi": 300,
                "preserve_aspect_ratio": False,
                "canvas_padding_mm": 2,
                "background": "white",
            }
        },
    )

    assert response.status_code == 200
    assert captured["preprocess"]["threshold"] == 90
    assert captured["preprocess"]["invert"] is True
    assert captured["preprocess"]["min_area"] == 12
    assert captured["preprocess"]["auto_crop"] is False
    assert captured["preprocess"]["denoise"] is False
    assert captured["preprocess"]["upscale_factor"] == 2
    assert captured["vectorize"]["min_area"] == 12
    assert captured["vectorize"]["smooth"] == 2.5
    assert captured["vectorize"]["output_unit"] == "mm"
    assert captured["vectorize"]["output_width_mm"] == 60
    assert captured["vectorize"]["output_height_mm"] == 40
    assert captured["vectorize"]["dpi"] == 300
    assert captured["vectorize"]["preserve_aspect_ratio"] is False
    assert captured["vectorize"]["canvas_padding_mm"] == 2
    assert captured["vectorize"]["background"] == "white"


def test_vectorize_api_pdf_failure_returns_warning(monkeypatch):
    upload = client.post(
        "/api/upload",
        files={"file": ("logo.png", make_logo_bytes(), "image/png")},
    )
    task_id = upload.json()["task_id"]

    def fail_pdf(*args, **kwargs):
        raise PdfExportError("boom")

    from app.services.pdf_export import PdfExportError

    monkeypatch.setattr(vectorize_api, "export_svg_to_pdf", fail_pdf)

    response = client.post(f"/api/vectorize/{task_id}", json={"options": {}})
    data = response.json()

    assert response.status_code == 200
    assert data["status"] == "success"
    assert data["svg_url"]
    assert data["pdf_url"] is None
    assert "PDF 生成失败，请下载 SVG 后用 Illustrator 打开另存为 PDF" in data["warnings"]
