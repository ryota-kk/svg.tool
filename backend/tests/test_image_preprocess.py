from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.services.image_preprocess import (
    ImagePreprocessError,
    apply_threshold,
    auto_crop_whitespace,
    invert_image,
    load_image,
    preprocess_image,
    remove_noise,
    to_grayscale,
)


def save_rgb_image(path: Path, size=(32, 32), background="white") -> Path:
    image = Image.new("RGB", size, background)
    image.save(path)
    return path


def test_load_image_reads_valid_image_with_special_filename(tmp_path):
    path = save_rgb_image(tmp_path / "中文 logo @1.png")

    image = load_image(path)

    assert image.shape[:2] == (32, 32)
    assert image.size > 0


def test_load_image_missing_path_raises_clear_error(tmp_path):
    with pytest.raises(ImagePreprocessError, match="Image path does not exist"):
        load_image(tmp_path / "missing.png")


def test_auto_crop_whitespace_crops_white_border(tmp_path):
    path = tmp_path / "logo.png"
    image = Image.new("RGB", (60, 60), "white")
    for x in range(22, 38):
        for y in range(18, 42):
            image.putpixel((x, y), (0, 0, 0))
    image.save(path)

    cropped = auto_crop_whitespace(load_image(path))

    assert cropped.shape[0] < 60
    assert cropped.shape[1] < 60
    assert cropped.shape[0] >= 24
    assert cropped.shape[1] >= 16


def test_auto_crop_whitespace_keeps_image_without_clear_border():
    image = np.full((20, 20), 255, dtype=np.uint8)
    image[:, 0] = 0
    image[:, -1] = 0

    cropped = auto_crop_whitespace(image)

    assert cropped.shape == image.shape


def test_to_grayscale_outputs_single_channel(tmp_path):
    image = load_image(save_rgb_image(tmp_path / "color.png"))

    gray = to_grayscale(image)

    assert gray.ndim == 2
    assert gray.shape == image.shape[:2]


def test_apply_threshold_outputs_black_and_white_values():
    image = np.array([[0, 127, 128, 255]], dtype=np.uint8)

    binary = apply_threshold(image, threshold=128)

    assert set(np.unique(binary).tolist()) <= {0, 255}
    assert binary.tolist() == [[0, 0, 0, 255]]


def test_remove_noise_removes_small_black_components():
    image = np.full((24, 24), 255, dtype=np.uint8)
    image[6:18, 6:18] = 0
    image[2, 2] = 0

    cleaned = remove_noise(image, min_area=8)

    assert cleaned[2, 2] == 255
    assert cleaned[10, 10] == 0


def test_invert_image_reverses_black_and_white():
    image = np.array([[0, 255]], dtype=np.uint8)

    inverted = invert_image(image)

    assert inverted.tolist() == [[255, 0]]


def test_preprocess_image_combines_steps_and_writes_png(tmp_path):
    input_path = tmp_path / "input.png"
    output_path = tmp_path / "processed" / "result.png"
    image = Image.new("RGB", (50, 50), "white")
    for x in range(20, 30):
        for y in range(20, 30):
            image.putpixel((x, y), (0, 0, 0))
    image.putpixel((3, 3), (0, 0, 0))
    image.save(input_path)

    processed = preprocess_image(
        input_path,
        output_path,
        {
            "auto_crop": True,
            "grayscale": True,
            "threshold": 128,
            "denoise": True,
            "min_area": 8,
            "invert": False,
        },
    )

    assert output_path.exists()
    assert processed.output_path == output_path
    assert processed.image.ndim == 2
    assert processed.width < 50
    assert processed.height < 50

    with Image.open(output_path) as saved:
        assert saved.format == "PNG"


def test_preprocess_image_rejects_corrupt_image(tmp_path):
    path = tmp_path / "corrupt.png"
    path.write_bytes(b"not an image")

    with pytest.raises(ImagePreprocessError, match="Cannot load image"):
        preprocess_image(path, tmp_path / "out.png")
