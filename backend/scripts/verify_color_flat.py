from __future__ import annotations

import json
import re
import sys
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: E402
from app.utils.config import RESULTS_DIR  # noqa: E402


def create_two_color_sample() -> Path:
    sample_path = ROOT / "samples" / "color" / "two_color_test.png"
    sample_path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (160, 100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 20, 70, 80), fill="#E53935")
    draw.ellipse((98, 22, 144, 68), fill="#1E88E5")
    image.save(sample_path)
    return sample_path


def has_red_and_blue(path: Path) -> bool:
    image = Image.open(path).convert("RGB")
    pixels = list(image.getdata())
    has_red = any(red > 180 and green < 120 and blue < 120 for red, green, blue in pixels)
    has_blue = any(blue > 150 and red < 120 and green < 160 for red, green, blue in pixels)
    return has_red and has_blue


def main() -> None:
    sample_path = create_two_color_sample()
    client = TestClient(app)
    buffer = BytesIO(sample_path.read_bytes())
    upload = client.post(
        "/api/upload",
        files={"file": (sample_path.name, buffer.getvalue(), "image/png")},
    )
    upload.raise_for_status()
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
    response.raise_for_status()
    data = response.json()
    result_dir = RESULTS_DIR / task_id
    svg_path = result_dir / "result.svg"
    preview_path = result_dir / "preview.png"
    pdf_path = result_dir / "result.pdf"
    svg = svg_path.read_text(encoding="utf-8")
    fills = sorted(set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg)))

    checks = {
        "task_id": task_id,
        "sample_path": str(sample_path),
        "svg_path": str(svg_path),
        "preview_path": str(preview_path),
        "pdf_path": str(pdf_path),
        "stats": data.get("stats", {}),
        "fills": fills,
        "has_color_layer": 'id="color-layer-' in svg,
        "has_image": "<image" in svg.lower(),
        "has_base64": "base64" in svg.lower(),
        "preview_has_red_and_blue": has_red_and_blue(preview_path),
        "pdf_exists": pdf_path.exists() and pdf_path.read_bytes().startswith(b"%PDF-"),
    }

    required = [
        checks["has_color_layer"],
        len(fills) >= 2,
        not checks["has_image"],
        not checks["has_base64"],
        checks["preview_has_red_and_blue"],
        checks["pdf_exists"],
        data.get("stats", {}).get("mode") == "color_flat",
        len(data.get("stats", {}).get("colors", [])) >= 2,
    ]
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    if not all(required):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
