from app.services.print_settings import calculate_output_size


def test_calculate_output_size_converts_px_to_mm():
    result = calculate_output_size(600, 300, {"output_unit": "mm", "dpi": 300})

    assert result["content_width_mm"] == 50.8
    assert result["content_height_mm"] == 25.4
    assert result["svg_width"] == "50.8mm"
    assert result["svg_height"] == "25.4mm"


def test_width_mm_preserves_aspect_ratio_and_calculates_height():
    result = calculate_output_size(600, 300, {"output_unit": "mm", "output_width_mm": 60})

    assert result["content_width_mm"] == 60
    assert result["content_height_mm"] == 30


def test_height_mm_preserves_aspect_ratio_and_calculates_width():
    result = calculate_output_size(600, 300, {"output_unit": "mm", "output_height_mm": 40})

    assert result["content_width_mm"] == 80
    assert result["content_height_mm"] == 40


def test_both_dimensions_with_preserve_ratio_uses_width_and_warns():
    result = calculate_output_size(
        600,
        300,
        {"output_unit": "mm", "output_width_mm": 60, "output_height_mm": 60, "preserve_aspect_ratio": True},
    )

    assert result["content_width_mm"] == 60
    assert result["content_height_mm"] == 30
    assert "已按宽度和保持比例自动修正输出高度" in result["warnings"]


def test_non_proportional_dimensions_warn_when_ratio_is_not_preserved():
    result = calculate_output_size(
        600,
        300,
        {"output_unit": "mm", "output_width_mm": 60, "output_height_mm": 60, "preserve_aspect_ratio": False},
    )

    assert result["content_width_mm"] == 60
    assert result["content_height_mm"] == 60
    assert "当前设置可能导致图形拉伸变形" in result["warnings"]


def test_canvas_padding_increases_canvas_size():
    result = calculate_output_size(600, 300, {"output_unit": "mm", "output_width_mm": 60, "canvas_padding_mm": 2})

    assert result["content_width_mm"] == 60
    assert result["content_height_mm"] == 30
    assert result["width_mm"] == 64
    assert result["height_mm"] == 34
    assert result["viewbox_width"] > 600
    assert result["viewbox_height"] > 300
