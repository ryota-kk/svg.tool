import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app
from app.services.cutline import CutlineError, generate_cutline_from_image, validate_cutline_svg
from app.utils.config import ORIGINALS_DIR, RESULTS_DIR


client = TestClient(app)


def make_rectangle_image(path: Path) -> Path:
    image = Image.new("RGB", (120, 90), "white")
    ImageDraw.Draw(image).rectangle((28, 22, 92, 68), fill="black")
    image.save(path)
    return path


def make_rectangle_bytes() -> bytes:
    buffer = BytesIO()
    image = Image.new("RGB", (120, 90), "white")
    ImageDraw.Draw(image).rectangle((28, 22, 92, 68), fill="black")
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_generate_cutline_from_rectangle_image(tmp_path):
    image_path = make_rectangle_image(tmp_path / "rect.png")
    svg_path = tmp_path / "cutline.svg"

    stats = generate_cutline_from_image(image_path, svg_path, {"threshold": 128, "smooth": 1.0})
    svg = svg_path.read_text(encoding="utf-8")

    assert stats["point_count"] >= 4
    assert "<svg" in svg
    assert "<path" in svg
    assert "CutContour" in svg
    assert "viewBox" in svg
    assert 'fill="none"' in svg
    assert 'stroke="#FF00FF"' in svg
    assert "<image" not in svg
    assert "base64" not in svg
    assert validate_cutline_svg(svg_path) is True


def test_generate_cutline_reports_no_valid_contour(tmp_path):
    path = tmp_path / "blank.png"
    Image.new("RGB", (80, 60), "white").save(path)

    try:
        generate_cutline_from_image(path, tmp_path / "cutline.svg", {})
    except CutlineError as exc:
        assert "No valid outer contour" in str(exc)
    else:
        raise AssertionError("blank image should not generate a cutline")


def test_cutline_api_generates_result_json_and_delete_removes_file():
    upload = client.post(
        "/api/upload",
        files={"file": ("label.png", make_rectangle_bytes(), "image/png")},
    )
    assert upload.status_code == 200
    task_id = upload.json()["task_id"]

    vectorized = client.post(f"/api/vectorize/{task_id}", json={"options": {}})
    assert vectorized.status_code == 200

    response = client.post(
        f"/api/cutline/{task_id}",
        json={"options": {"threshold": 128, "invert": False, "smooth": 1.0, "padding_px": 0}},
    )
    data = response.json()

    assert response.status_code == 200
    assert data["task_id"] == task_id
    assert data["status"] == "success"
    assert data["cutline_url"] == f"/static/results/{task_id}/cutline.svg"
    assert data["download_filenames"]["cutline"] == "label-cutline.svg"

    cutline_path = RESULTS_DIR / task_id / "cutline.svg"
    assert cutline_path.exists()
    assert "CutContour" in cutline_path.read_text(encoding="utf-8")

    result_json = json.loads((RESULTS_DIR / task_id / "result.json").read_text(encoding="utf-8"))
    assert result_json["cutline_url"] == f"/static/results/{task_id}/cutline.svg"
    assert result_json["svg_url"] == f"/static/results/{task_id}/result.svg"
    assert result_json["preview_url"] == f"/static/results/{task_id}/preview.png"
    assert result_json["pdf_url"] == f"/static/results/{task_id}/result.pdf"

    regenerated = client.post(f"/api/vectorize/{task_id}", json={"options": {"background": "white"}})
    assert regenerated.status_code == 200
    assert regenerated.json()["cutline_url"] == f"/static/results/{task_id}/cutline.svg"

    static_response = client.get(data["cutline_url"])
    assert static_response.status_code == 200

    delete = client.delete(f"/api/tasks/{task_id}")
    assert delete.status_code == 200
    assert not cutline_path.exists()
    assert not (RESULTS_DIR / task_id).exists()
    assert not list(ORIGINALS_DIR.glob(f"{task_id}.*"))


def test_cutline_api_unknown_task_returns_404():
    response = client.post(f"/api/cutline/{uuid4()}", json={"options": {}})

    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found."


def test_cutline_api_reports_no_valid_contour():
    buffer = BytesIO()
    Image.new("RGB", (80, 60), "white").save(buffer, format="PNG")
    upload = client.post("/api/upload", files={"file": ("blank.png", buffer.getvalue(), "image/png")})
    assert upload.status_code == 200
    task_id = upload.json()["task_id"]

    response = client.post(f"/api/cutline/{task_id}", json={"options": {}})

    assert response.status_code == 400
    assert "No valid outer contour" in response.json()["detail"]
