from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api import upload as upload_module
from app.main import app
from app.utils.config import ORIGINALS_DIR


client = TestClient(app)


def make_image_bytes(image_format: str = "PNG") -> bytes:
    image = Image.new("RGB", (16, 12), "white")
    buffer = BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("filename", "content_type", "image_format"),
    [
        ("sample.jpg", "image/jpeg", "JPEG"),
        ("sample.jpeg", "image/jpeg", "JPEG"),
        ("sample.png", "image/png", "PNG"),
    ],
)
def test_upload_accepts_jpg_jpeg_and_png(filename, content_type, image_format):
    response = client.post(
        "/api/upload",
        files={"file": (filename, make_image_bytes(image_format), content_type)},
    )

    assert response.status_code == 200
    data = response.json()
    assert {"task_id", "original_url", "filename", "image_analysis"} <= set(data.keys())
    assert data["task_id"]
    assert data["original_url"] == f"/static/originals/{data['filename']}"
    assert data["image_analysis"]["width"] == 16
    assert data["image_analysis"]["height"] == 12

    saved_path = ORIGINALS_DIR / data["filename"]
    assert saved_path.exists()
    assert saved_path.parent == ORIGINALS_DIR

    static_response = client.get(data["original_url"])
    assert static_response.status_code == 200


def test_upload_rejects_empty_file():
    response = client.post(
        "/api/upload",
        files={"file": ("empty.png", b"", "image/png")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Uploaded file is empty."


@pytest.mark.parametrize(
    ("filename", "content_type", "content"),
    [
        ("bad.svg", "image/svg+xml", b"<svg></svg>"),
        ("bad.pdf", "application/pdf", b"%PDF-1.4"),
        ("bad.exe", "application/octet-stream", b"MZ"),
    ],
)
def test_upload_rejects_unsupported_file_types(filename, content_type, content):
    response = client.post(
        "/api/upload",
        files={"file": (filename, content, content_type)},
    )

    assert response.status_code == 400


def test_upload_rejects_fake_image_content():
    response = client.post(
        "/api/upload",
        files={"file": ("fake.png", b"not a real png", "image/png")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Uploaded file is not a valid JPG or PNG image."


def test_upload_rejects_files_over_20mb():
    response = client.post(
        "/api/upload",
        files={
            "file": (
                "large.png",
                b"0" * (upload_module.MAX_UPLOAD_SIZE + 1),
                "image/png",
            )
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Uploaded file exceeds the 20MB limit."


def test_upload_returns_500_when_save_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(upload_module, "ORIGINALS_DIR", tmp_path / "missing" / "originals")

    response = client.post(
        "/api/upload",
        files={"file": ("sample.png", make_image_bytes("PNG"), "image/png")},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Failed to save uploaded file."
