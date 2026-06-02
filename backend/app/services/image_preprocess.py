from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from app.utils.config import PROCESSED_DIR


class ImagePreprocessError(ValueError):
    """Raised when an image cannot be loaded or preprocessed."""


@dataclass
class ProcessedImage:
    image: np.ndarray
    output_path: Path
    width: int
    height: int

    @property
    def mask(self) -> np.ndarray:
        gray = to_grayscale(self.image)
        _, mask = cv2.threshold(255 - gray, 127, 255, cv2.THRESH_BINARY)
        return mask


DEFAULT_OPTIONS = {
    "auto_crop": True,
    "grayscale": True,
    "threshold": 128,
    "denoise": True,
    "min_area": 8,
    "invert": False,
    "upscale_factor": 1,
}

DEFAULT_COLOR_OPTIONS = {
    "auto_crop": True,
    "upscale_factor": 1,
}


def _ensure_image(image: np.ndarray | None, action: str) -> np.ndarray:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ImagePreprocessError(f"Cannot {action}: image data is empty.")
    return image


def load_image(path: str | Path) -> np.ndarray:
    image_path = Path(path)
    if not image_path.exists():
        raise ImagePreprocessError(f"Image path does not exist: {image_path}")
    if not image_path.is_file():
        raise ImagePreprocessError(f"Image path is not a file: {image_path}")

    try:
        raw_bytes = image_path.read_bytes()
        with Image.open(BytesIO(raw_bytes)) as pil_image:
            pil_image.verify()

        buffer = np.frombuffer(raw_bytes, dtype=np.uint8)
        image = cv2.imdecode(buffer, cv2.IMREAD_UNCHANGED)
    except (OSError, UnidentifiedImageError, cv2.error) as exc:
        raise ImagePreprocessError(f"Cannot load image: {image_path}") from exc

    if image is None:
        raise ImagePreprocessError(f"Cannot decode image: {image_path}")

    return image


def to_grayscale(image: np.ndarray) -> np.ndarray:
    image = _ensure_image(image, "convert to grayscale")
    try:
        if image.ndim == 2:
            return image.copy()
        if image.ndim == 3 and image.shape[2] == 3:
            return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if image.ndim == 3 and image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot convert image to grayscale.") from exc

    raise ImagePreprocessError(f"Unsupported image shape for grayscale conversion: {image.shape}")


def auto_crop_whitespace(image: np.ndarray) -> np.ndarray:
    image = _ensure_image(image, "auto crop whitespace")
    try:
        gray = to_grayscale(image)
        alpha = image[:, :, 3] if image.ndim == 3 and image.shape[2] == 4 else None

        content_mask = gray < 245
        if alpha is not None:
            content_mask |= alpha < 250

        points = cv2.findNonZero(content_mask.astype(np.uint8))
        if points is None:
            return image.copy()

        x, y, w, h = cv2.boundingRect(points)
        height, width = gray.shape[:2]

        left = x
        top = y
        right = width - (x + w)
        bottom = height - (y + h)
        largest_margin = max(left, top, right, bottom)

        if largest_margin < 3 or (w / width > 0.96 and h / height > 0.96):
            return image.copy()

        padding = 2
        x0 = max(x - padding, 0)
        y0 = max(y - padding, 0)
        x1 = min(x + w + padding, width)
        y1 = min(y + h + padding, height)
        return image[y0:y1, x0:x1].copy()
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot auto crop whitespace.") from exc


def apply_threshold(image: np.ndarray, threshold: int = 128) -> np.ndarray:
    image = _ensure_image(image, "apply threshold")
    if not 0 <= int(threshold) <= 255:
        raise ImagePreprocessError("Threshold must be between 0 and 255.")

    try:
        gray = to_grayscale(image)
        _, binary = cv2.threshold(gray, int(threshold), 255, cv2.THRESH_BINARY)
        return binary
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot apply threshold.") from exc


def remove_noise(image: np.ndarray, min_area: int = 8) -> np.ndarray:
    image = _ensure_image(image, "remove noise")
    if int(min_area) < 1:
        raise ImagePreprocessError("min_area must be greater than 0.")

    try:
        gray = to_grayscale(image)
        _, binary = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
        foreground = (binary == 0).astype(np.uint8)
        component_count, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, 8)

        cleaned = binary.copy()
        for label in range(1, component_count):
            area = stats[label, cv2.CC_STAT_AREA]
            if area < int(min_area):
                cleaned[labels == label] = 255

        return cleaned
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot remove noise.") from exc


def invert_image(image: np.ndarray) -> np.ndarray:
    image = _ensure_image(image, "invert image")
    try:
        return cv2.bitwise_not(image)
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot invert image.") from exc


def upscale_image(image: np.ndarray, upscale_factor: int = 1) -> np.ndarray:
    image = _ensure_image(image, "upscale image")
    factor = int(upscale_factor)
    if factor not in {1, 2, 3}:
        raise ImagePreprocessError("upscale_factor must be 1, 2, or 3.")
    if factor == 1:
        return image.copy()

    try:
        return cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    except cv2.error as exc:
        raise ImagePreprocessError("Cannot upscale image.") from exc


def _save_png(image: np.ndarray, output_path: Path) -> None:
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if image.ndim == 2:
            pil_image = Image.fromarray(image, mode="L")
        elif image.ndim == 3 and image.shape[2] == 3:
            pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        elif image.ndim == 3 and image.shape[2] == 4:
            pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGRA2RGBA))
        else:
            raise ImagePreprocessError(f"Unsupported image shape for PNG output: {image.shape}")
        pil_image.save(output_path, format="PNG")
    except OSError as exc:
        raise ImagePreprocessError(f"Cannot save processed image: {output_path}") from exc


def preprocess_image(
    input_path: str | Path,
    output_path: str | Path | None = None,
    options: dict[str, Any] | None = None,
) -> ProcessedImage:
    merged_options = {**DEFAULT_OPTIONS, **(options or {})}
    image = load_image(input_path)

    image = upscale_image(image, int(merged_options.get("upscale_factor", 1)))

    if merged_options.get("auto_crop", True):
        image = auto_crop_whitespace(image)

    if merged_options.get("grayscale", True):
        image = to_grayscale(image)

    threshold = merged_options.get("threshold", 128)
    if threshold is not None:
        image = apply_threshold(image, int(threshold))

    if merged_options.get("denoise", True):
        image = remove_noise(image, int(merged_options.get("min_area", 8)))

    if merged_options.get("invert", False):
        image = invert_image(image)

    target_path = Path(output_path) if output_path else PROCESSED_DIR / f"{Path(input_path).stem}_processed.png"
    if target_path.suffix.lower() != ".png":
        target_path = target_path.with_suffix(".png")

    _save_png(image, target_path)

    height, width = image.shape[:2]
    return ProcessedImage(image=image, output_path=target_path, width=width, height=height)


def prepare_color_image(
    input_path: str | Path,
    output_path: str | Path | None = None,
    options: dict[str, Any] | None = None,
) -> ProcessedImage:
    """Prepare a color image without grayscale, threshold, invert, or binary denoise steps."""

    merged_options = {**DEFAULT_COLOR_OPTIONS, **(options or {})}
    image = load_image(input_path)
    image = upscale_image(image, int(merged_options.get("upscale_factor", 1)))

    if merged_options.get("auto_crop", True):
        image = auto_crop_whitespace(image)

    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    target_path = Path(output_path) if output_path else PROCESSED_DIR / f"{Path(input_path).stem}_color.png"
    if target_path.suffix.lower() != ".png":
        target_path = target_path.with_suffix(".png")

    _save_png(image, target_path)

    height, width = image.shape[:2]
    return ProcessedImage(image=image, output_path=target_path, width=width, height=height)
