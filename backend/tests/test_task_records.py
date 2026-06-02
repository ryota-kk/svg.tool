import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app
from app.services.task_records import build_download_filenames, read_task_result, sanitize_filename, write_task_result
from app.utils.config import ORIGINALS_DIR, PROCESSED_DIR, RESULTS_DIR


client = TestClient(app)


def make_png(path: Path) -> bytes:
    image = Image.new("RGB", (80, 60), "white")
    ImageDraw.Draw(image).rectangle((20, 16, 60, 44), fill="black")
    image.save(path)
    return path.read_bytes()


def upload_and_vectorize(filename: str = "中文 logo?.png") -> dict:
    temp_path = RESULTS_DIR / "tmp-test-upload.png"
    temp_path.parent.mkdir(parents=True, exist_ok=True)
    content = make_png(temp_path)
    upload = client.post("/api/upload", files={"file": (filename, content, "image/png")})
    assert upload.status_code == 200
    task_id = upload.json()["task_id"]
    response = client.post(f"/api/vectorize/{task_id}", json={"options": {}})
    assert response.status_code == 200
    return response.json()


def test_sanitize_filename_removes_unsafe_characters_and_keeps_chinese():
    assert sanitize_filename("../中文 logo?:*.png") == "中文-logo"
    assert sanitize_filename("   ") == "file"


def test_build_download_filenames_uses_original_filename_or_task_id():
    filenames = build_download_filenames("中文 logo?.png", "task-1")

    assert filenames["svg"] == "中文-logo-vectorized.svg"
    assert filenames["pdf"] == "中文-logo-vectorized.pdf"
    assert filenames["png"] == "中文-logo-preview.png"
    assert filenames["json"] == "中文-logo-result.json"
    assert filenames["cutline"] == "中文-logo-cutline.svg"
    assert filenames["ocr"] == "中文-logo-ocr.json"
    assert filenames["text_layout_svg"] == "中文-logo-text-layout.svg"
    assert filenames["text_layout_pdf"] == "中文-logo-text-layout.pdf"

    fallback = build_download_filenames(None, "task-1")
    assert fallback["svg"] == "vectorized-task-1.svg"
    assert fallback["pdf"] == "vectorized-task-1.pdf"
    assert fallback["png"] == "preview-task-1.png"
    assert fallback["json"] == "result-task-1.json"
    assert fallback["cutline"] == "cutline-task-1.svg"
    assert fallback["ocr"] == "ocr-task-1.json"
    assert fallback["text_layout_svg"] == "text-layout-task-1.svg"
    assert fallback["text_layout_pdf"] == "text-layout-task-1.pdf"


def test_vectorize_writes_default_task_metadata_and_updates_result_json():
    first = upload_and_vectorize("logo.png")
    task_id = first["task_id"]
    result_path = RESULTS_DIR / task_id / "result.json"

    assert result_path.exists()
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["task_id"] == task_id
    assert payload["download_filenames"]["svg"] == "logo-vectorized.svg"
    assert payload["customer_name"] == ""
    assert payload["order_no"] == ""
    assert payload["remark"] == ""
    assert payload["manual_status"] == "unreviewed"
    assert payload["tags"] == []
    assert payload["stats"]["path_count"] >= 1
    assert payload["print_settings"]

    patch = client.patch(
        f"/api/tasks/{task_id}",
        json={
            "customer_name": "客户A",
            "order_no": "SO20260528001",
            "remark": "低清 logo，边缘需确认",
            "manual_status": "needs_adjustment",
            "tags": ["低清", "黑白logo"],
        },
    )
    assert patch.status_code == 200

    second = client.post(f"/api/vectorize/{task_id}", json={"options": {"background": "white"}})
    assert second.status_code == 200
    updated = json.loads(result_path.read_text(encoding="utf-8"))
    assert updated["updated_at"] >= payload["updated_at"]
    assert updated["print_settings"]["background"] == "white"
    assert updated["customer_name"] == "客户A"
    assert updated["order_no"] == "SO20260528001"
    assert updated["manual_status"] == "needs_adjustment"
    assert updated["tags"] == ["低清", "黑白logo"]


def test_old_result_json_missing_metadata_is_normalized():
    task_id = "legacy-task"
    write_task_result(
        task_id,
        {
            "task_id": task_id,
            "original_filename": "legacy.png",
            "created_at": "2026-05-28T00:00:00+00:00",
            "updated_at": "2026-05-28T00:00:00+00:00",
            "status": "success",
            "warnings": [],
        },
    )

    payload_path = RESULTS_DIR / task_id / "result.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    payload.pop("customer_name")
    payload.pop("order_no")
    payload.pop("remark")
    payload.pop("manual_status")
    payload.pop("tags")
    payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    normalized = read_task_result(task_id)
    assert normalized["customer_name"] == ""
    assert normalized["order_no"] == ""
    assert normalized["remark"] == ""
    assert normalized["manual_status"] == "unreviewed"
    assert normalized["tags"] == []


def test_patch_task_metadata_rejects_system_fields_and_invalid_status():
    data = upload_and_vectorize("patch-logo.png")
    task_id = data["task_id"]

    response = client.patch(f"/api/tasks/{task_id}", json={"svg_url": "/bad.svg"})
    assert response.status_code == 400

    response = client.patch(f"/api/tasks/{task_id}", json={"manual_status": "bad"})
    assert response.status_code == 400

    missing = client.patch("/api/tasks/not-a-real-task", json={"customer_name": "客户A"})
    assert missing.status_code == 404


def test_tasks_api_search_filter_and_delete_task():
    data = upload_and_vectorize("history-logo.png")
    task_id = data["task_id"]
    patch = client.patch(
        f"/api/tasks/{task_id}",
        json={
            "customer_name": "客户A",
            "order_no": "SO20260528001",
            "remark": "需要人工确认",
            "manual_status": "usable",
            "tags": ["黑白logo", "VIP"],
        },
    )
    assert patch.status_code == 200

    assert any(item["task_id"] == task_id for item in client.get("/api/tasks?keyword=history").json())
    assert any(item["task_id"] == task_id for item in client.get("/api/tasks?keyword=客户A").json())
    assert any(item["task_id"] == task_id for item in client.get("/api/tasks?keyword=SO20260528001").json())
    assert any(item["task_id"] == task_id for item in client.get("/api/tasks?keyword=VIP").json())
    assert any(item["task_id"] == task_id for item in client.get("/api/tasks?manual_status=usable").json())

    warnings_items = client.get("/api/tasks?has_warnings=true").json()
    assert isinstance(warnings_items, list)

    detail = client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    assert detail.json()["download_filenames"]["pdf"] == "history-logo-vectorized.pdf"

    delete = client.delete(f"/api/tasks/{task_id}")
    assert delete.status_code == 200
    assert delete.json()["status"] == "success"
    assert not (RESULTS_DIR / task_id).exists()
    assert not (PROCESSED_DIR / task_id).exists()
    assert not list(ORIGINALS_DIR.glob(f"{task_id}.*"))

    listed_after_delete = client.get("/api/tasks")
    assert all(item["task_id"] != task_id for item in listed_after_delete.json())


def test_tasks_api_unknown_task_returns_404():
    response = client.get("/api/tasks/not-a-real-task")

    assert response.status_code == 404
