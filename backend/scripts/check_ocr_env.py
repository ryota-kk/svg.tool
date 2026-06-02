from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def main() -> dict:
    tesseract_cmd_effective = _resolve_tesseract_cmd()
    result = {
        "pytesseract_available": False,
        "tesseract_command_available": False,
        "tesseract_version": None,
        "languages": [],
        "supports_eng": False,
        "supports_chi_sim": False,
        "tesseract_cmd_env": os.getenv("TESSERACT_CMD"),
        "tesseract_cmd_effective": tesseract_cmd_effective,
        "ocr_enabled": str(os.getenv("OCR_ENABLED", "true")).lower() not in {"0", "false", "no", "off"},
        "warnings": [],
    }

    try:
        import pytesseract

        result["pytesseract_available"] = True
        if tesseract_cmd_effective:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd_effective
        result["tesseract_cmd_effective"] = pytesseract.pytesseract.tesseract_cmd
        try:
            result["tesseract_version"] = str(pytesseract.get_tesseract_version())
        except Exception as exc:
            result["warnings"].append(f"pytesseract version check failed: {exc}")
        try:
            result["languages"] = sorted(pytesseract.get_languages(config=""))
        except Exception as exc:
            result["warnings"].append(f"pytesseract language check failed: {exc}")
    except Exception as exc:
        result["warnings"].append(f"pytesseract import failed: {exc}")

    command = result["tesseract_cmd_effective"] or shutil.which("tesseract")
    if command:
        try:
            completed = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=10)
            result["tesseract_command_available"] = completed.returncode == 0
            if not result["tesseract_version"] and completed.stdout:
                result["tesseract_version"] = completed.stdout.splitlines()[0]
            if completed.returncode != 0:
                result["warnings"].append(completed.stderr.strip() or "tesseract --version failed")
        except Exception as exc:
            result["warnings"].append(f"tesseract command failed: {exc}")
    else:
        result["warnings"].append("tesseract command was not found on PATH and TESSERACT_CMD is not set")

    result["supports_eng"] = "eng" in result["languages"]
    result["supports_chi_sim"] = "chi_sim" in result["languages"]
    if not result["supports_eng"]:
        result["warnings"].append("eng language pack is not available")
    if not result["supports_chi_sim"]:
        result["warnings"].append("chi_sim language pack is not available")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def _resolve_tesseract_cmd() -> str | None:
    env_path = os.getenv("TESSERACT_CMD")
    if env_path:
        return env_path

    path_command = shutil.which("tesseract")
    if path_command:
        return path_command

    for candidate in (
        Path("C:/Program Files/Tesseract-OCR/tesseract.exe"),
        Path("C:/Program Files (x86)/Tesseract-OCR/tesseract.exe"),
    ):
        if candidate.exists():
            return str(candidate)
    return None


if __name__ == "__main__":
    main()
