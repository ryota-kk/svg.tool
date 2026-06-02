import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.api import ocr as ocr_api
from app.main import app
from app.services.text_layout import generate_text_layout_svg, validate_text_layout_svg
from app.utils.config import ORIGINALS_DIR, RESULTS_DIR
from app.utils.database import delete_asset


client = TestClient(app)


def make_text_label_bytes() -> bytes:
    image = Image.new("RGB", (260, 140), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 12, 248, 128), outline="black", width=2)
    draw.text((36, 42), "WARNING", fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def upload_text_label(filename: str = "text-label.png") -> str:
    upload = client.post("/api/upload", files={"file": (filename, make_text_label_bytes(), "image/png")})
    assert upload.status_code == 200
    return upload.json()["task_id"]


def fake_ocr_result(*_args, **_kwargs):
    return {
        "items": [
            {
                "id": "text_1",
                "text": "WARNING",
                "confidence": 0.95,
                "bbox": {"x": 36, "y": 42, "width": 120, "height": 30},
                "font_size": 24,
            }
        ],
        "warnings": [],
        "width": 260,
        "height": 140,
    }


def test_ocr_api_returns_items_and_saves_ocr_json(monkeypatch):
    monkeypatch.setattr(ocr_api, "run_ocr_on_image", fake_ocr_result)
    task_id = upload_text_label("ocr-label.png")

    response = client.post(f"/api/ocr/{task_id}", json={"options": {"language": "auto", "preprocess": True}})
    data = response.json()

    assert response.status_code == 200
    assert data["task_id"] == task_id
    assert data["status"] == "success"
    assert data["ocr_items"][0]["text"] == "WARNING"
    assert data["ocr_items"][0]["bbox"]["width"] == 120
    assert data["ocr_url"] == f"/static/results/{task_id}/ocr.json"
    assert data["download_filenames"]["ocr"] == "ocr-label-ocr.json"

    ocr_path = RESULTS_DIR / task_id / "ocr.json"
    assert ocr_path.exists()
    payload = json.loads(ocr_path.read_text(encoding="utf-8"))
    assert payload["ocr_items"][0]["confidence"] == 0.95

    result_json = json.loads((RESULTS_DIR / task_id / "result.json").read_text(encoding="utf-8"))
    assert result_json["ocr_url"] == f"/static/results/{task_id}/ocr.json"
    assert result_json["ocr_items"][0]["text"] == "WARNING"


def test_ocr_api_works_with_original_only_without_result_json(monkeypatch):
    monkeypatch.setattr(ocr_api, "run_ocr_on_image", fake_ocr_result)
    task_id = upload_text_label("original-only.png")
    result_json_path = RESULTS_DIR / task_id / "result.json"
    if result_json_path.exists():
        result_json_path.unlink()

    response = client.post(f"/api/ocr/{task_id}", json={"options": {"language": "auto"}})
    data = response.json()

    assert response.status_code == 200
    assert data["ocr_items"][0]["text"] == "WARNING"
    assert (RESULTS_DIR / task_id / "ocr.json").exists()
    result_json = json.loads(result_json_path.read_text(encoding="utf-8"))
    assert result_json["task_id"] == task_id
    assert result_json["ocr_url"] == f"/static/results/{task_id}/ocr.json"
    assert result_json["original_url"].startswith("/static/originals/")


def test_ocr_api_works_when_database_asset_is_missing_but_original_exists(monkeypatch):
    monkeypatch.setattr(ocr_api, "run_ocr_on_image", fake_ocr_result)
    task_id = upload_text_label("db-missing.png")
    delete_asset(task_id)

    response = client.post(f"/api/ocr/{task_id}", json={"options": {"language": "auto"}})
    data = response.json()

    assert response.status_code == 200
    assert data["task_id"] == task_id
    assert data["ocr_items"][0]["text"] == "WARNING"
    assert (RESULTS_DIR / task_id / "ocr.json").exists()


def test_ocr_api_unknown_task_returns_404():
    response = client.post(f"/api/ocr/{uuid4()}", json={"options": {}})

    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found or original image missing"


def test_ocr_dependency_unavailable_returns_warning(monkeypatch):
    def no_ocr(*_args, **_kwargs):
        return {"items": [], "warnings": ["本地 OCR 依赖不可用"], "width": 260, "height": 140}

    monkeypatch.setattr(ocr_api, "run_ocr_on_image", no_ocr)
    task_id = upload_text_label("no-ocr.png")

    response = client.post(f"/api/ocr/{task_id}", json={"options": {}})
    data = response.json()

    assert response.status_code == 200
    assert data["ocr_items"] == []
    assert any("OCR" in warning for warning in data["warnings"])


def test_generate_text_layout_svg_contains_real_text(tmp_path):
    stats = generate_text_layout_svg(
        "layout-test",
        {"width": 260, "height": 140},
        [
            {
                "id": "text_1",
                "text": "WARNING",
                "bbox": {"x": 36, "y": 42, "width": 120, "height": 30},
                "font_size": 24,
            }
        ],
        {"font_family": "Arial, sans-serif", "fill": "#000000"},
    )
    svg_path = Path(stats["output_path"])
    svg = svg_path.read_text(encoding="utf-8")

    assert stats["text_count"] == 1
    assert "<text" in svg
    assert "WARNING" in svg
    assert "<image" not in svg
    assert "base64" not in svg
    assert validate_text_layout_svg(svg_path) is True


def test_ocr_layout_api_generates_svg_pdf_or_warning_and_updates_result_json(monkeypatch):
    monkeypatch.setattr(ocr_api, "run_ocr_on_image", fake_ocr_result)
    task_id = upload_text_label("layout-label.png")
    ocr_response = client.post(f"/api/ocr/{task_id}", json={"options": {}})
    assert ocr_response.status_code == 200
    items = ocr_response.json()["ocr_items"]
    items[0]["text"] = "DANGER"

    response = client.post(
        f"/api/ocr-layout/{task_id}",
        json={"items": items, "options": {"font_family": "Arial, sans-serif", "fill": "#000000"}},
    )
    data = response.json()

    assert response.status_code == 200
    assert data["text_layout_svg_url"] == f"/static/results/{task_id}/text_layout.svg"
    assert data["text_layout_pdf_url"] == f"/static/results/{task_id}/text_layout.pdf" or any(
        "PDF" in warning for warning in data["warnings"]
    )

    svg_path = RESULTS_DIR / task_id / "text_layout.svg"
    assert svg_path.exists()
    svg = svg_path.read_text(encoding="utf-8")
    assert "<text" in svg
    assert "DANGER" in svg
    assert "<image" not in svg
    assert "base64" not in svg

    result_json = json.loads((RESULTS_DIR / task_id / "result.json").read_text(encoding="utf-8"))
    assert result_json["text_layout_svg_url"] == f"/static/results/{task_id}/text_layout.svg"
    assert result_json["ocr_items"][0]["text"] == "DANGER"

    delete = client.delete(f"/api/tasks/{task_id}")
    assert delete.status_code == 200
    assert not svg_path.exists()
    assert not (RESULTS_DIR / task_id).exists()
    assert not list(ORIGINALS_DIR.glob(f"{task_id}.*"))
