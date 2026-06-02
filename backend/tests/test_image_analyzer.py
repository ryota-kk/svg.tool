from pathlib import Path

from PIL import Image, ImageDraw

from app.services.image_analyzer import analyze_image_quality


def test_analyze_image_quality_returns_dimensions(tmp_path):
    path = tmp_path / "logo.png"
    image = Image.new("RGB", (420, 360), "white")
    ImageDraw.Draw(image).rectangle((120, 100, 300, 260), fill="black")
    image.save(path)

    result = analyze_image_quality(path)

    assert result["width"] == 420
    assert result["height"] == 360
    assert result["recommended_mode"] == "logo_bw"
    assert result["color_analysis"]["is_grayscale"] is True
    assert "reason" in result
    assert "suggested_options" in result


def test_analyze_image_quality_recommends_color_flat_for_few_color_logo(tmp_path):
    path = tmp_path / "color-logo.png"
    image = Image.new("RGB", (420, 360), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((80, 90, 190, 270), fill="#e53935")
    draw.ellipse((230, 100, 340, 250), fill="#1e88e5")
    image.save(path)

    result = analyze_image_quality(path)

    assert result["recommended_mode"] == "color_flat"
    assert result["color_analysis"]["is_flat_color"] is True
    assert result["color_analysis"]["estimated_color_count"] >= 2
    assert result["suggested_options"]["mode"] == "color_flat"
    assert result["suggested_options"]["color_count"] >= 2
    assert "少量主色" in result["reason"]


def test_analyze_image_quality_warns_for_low_resolution(tmp_path):
    path = tmp_path / "low.png"
    Image.new("RGB", (120, 90), "white").save(path)

    result = analyze_image_quality(path)

    assert result["is_low_resolution"] is True
    assert result["resolution_level"] == "low"
    assert any("分辨率较低" in warning for warning in result["warnings"])
    assert result["suggested_options"]["upscale_factor"] == 2


def test_analyze_image_quality_warns_for_many_small_details(tmp_path):
    path = tmp_path / "small-text.png"
    image = Image.new("RGB", (500, 240), "white")
    draw = ImageDraw.Draw(image)
    for row in range(8):
        for col in range(24):
            x = 12 + col * 20
            y = 12 + row * 26
            draw.rectangle((x, y, x + 6, y + 8), fill="black")
    image.save(path)

    result = analyze_image_quality(path)

    assert result["has_many_small_details"] is True
    assert result["likely_text_heavy"] is True
    assert result["recommended_use"] in {"caution", "not_recommended"}
    assert any("细小文字" in warning for warning in result["warnings"])


def test_analyze_image_quality_does_not_recommend_color_flat_for_photo_like_image(tmp_path):
    path = tmp_path / "photo-like.png"
    image = Image.new("RGB", (420, 320), "white")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            pixels[x, y] = ((x * 5 + y * 3) % 255, (x * 2 + y * 7) % 255, (x * 11 + y) % 255)
    image.save(path)

    result = analyze_image_quality(path)

    assert result["recommended_mode"] == "keep_bitmap"
    assert result["recommended_use"] == "not_recommended"


def test_analyze_image_quality_does_not_recommend_codes(tmp_path):
    path = tmp_path / "qrcode-like.png"
    image = Image.new("RGB", (180, 180), "white")
    draw = ImageDraw.Draw(image)
    for y in range(15):
        for x in range(15):
            if (x * 7 + y * 11 + x * y) % 5 in {0, 1}:
                draw.rectangle((x * 12, y * 12, x * 12 + 11, y * 12 + 11), fill="black")
    image.save(path)

    result = analyze_image_quality(path)

    assert result["recommended_mode"] == "keep_bitmap"
    assert result["recommended_use"] == "not_recommended"
    assert any("二维码" in warning or "条形码" in warning for warning in result["warnings"])
