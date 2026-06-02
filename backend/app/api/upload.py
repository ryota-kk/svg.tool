from pathlib import Path
from uuid import uuid4
from io import BytesIO

from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from app.services.image_analyzer import safe_analyze_image_quality
from app.utils.config import ORIGINALS_DIR
from app.utils.database import create_asset

router = APIRouter(tags=["upload"])

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png"}
ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png"}
ALLOWED_IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png"}
MAX_UPLOAD_SIZE = 20 * 1024 * 1024


@router.post("/upload")
async def upload_image(file: UploadFile = File(...)):
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="Only JPG and PNG images are supported.")

    original_name = Path(file.filename or "").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=400, detail="Only JPG and PNG images are supported.")

    content = await file.read(MAX_UPLOAD_SIZE + 1)

    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds the 20MB limit.")

    try:
        with Image.open(BytesIO(content)) as image:
            image.verify()
            detected_suffix = ALLOWED_IMAGE_FORMATS.get(image.format)
    except (UnidentifiedImageError, OSError):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid JPG or PNG image.") from None

    if detected_suffix is None:
        raise HTTPException(status_code=400, detail="Only JPG and PNG images are supported.")

    task_id = str(uuid4())
    target_path = ORIGINALS_DIR / f"{task_id}{detected_suffix}"

    try:
        target_path.write_bytes(content)
        create_asset(
            asset_id=task_id,
            original_filename=original_name or target_path.name,
            original_path=str(target_path),
        )
    except OSError:
        raise HTTPException(status_code=500, detail="Failed to save uploaded file.") from None

    image_analysis = safe_analyze_image_quality(target_path)

    return {
        "task_id": task_id,
        "original_url": f"/static/originals/{target_path.name}",
        "filename": target_path.name,
        "original_filename": original_name or target_path.name,
        "image_analysis": image_analysis,
    }
