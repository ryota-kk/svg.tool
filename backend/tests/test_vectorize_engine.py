from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageDraw

from app.services.vectorize_engine import validate_svg_output, vectorize_bw_to_svg, vectorize_color_flat_to_svg


def save_shape(path: Path, draw_fn, size=(96, 96), background=255) -> Path:
    image = Image.new("L", size, background)
    draw = ImageDraw.Draw(image)
    draw_fn(draw)
    image.save(path)
    return path


def count_line_commands(svg: str) -> int:
    return svg.count(" L ")


def test_vectorize_bw_to_svg_generates_editable_svg_path(tmp_path):
    input_path = save_shape(tmp_path / "circle.png", lambda draw: draw.ellipse((20, 20, 76, 76), fill=0))
    output_path = tmp_path / "storage" / "results" / "task-1" / "result.svg"

    stats = vectorize_bw_to_svg(
        input_path,
        output_path,
        {"threshold": 128, "min_area": 8, "invert": False, "smooth": 1.0, "mode": "logo_bw"},
    )

    svg = output_path.read_text(encoding="utf-8")
    assert output_path.exists()
    assert stats["output_path"] == str(output_path)
    assert stats["path_count"] >= 1
    assert stats["contour_count"] >= 1
    assert "<svg" in svg
    assert "<path" in svg
    assert '<g id="vector-art">' in svg
    assert "viewBox" in svg
    assert 'stroke="none"' in svg
    assert 'fill-rule="evenodd"' in svg
    assert "<image" not in svg
    assert "base64" not in svg


def test_validate_svg_output_parses_xml_and_counts_paths(tmp_path):
    input_path = save_shape(tmp_path / "rectangle.png", lambda draw: draw.rectangle((20, 24, 72, 70), fill=0))
    output_path = tmp_path / "result.svg"

    vectorize_bw_to_svg(input_path, output_path)

    validation = validate_svg_output(output_path)
    ElementTree.parse(output_path)
    assert validation["path_count"] == 1
    assert validation["size_bytes"] > 0


def test_ring_shape_keeps_hole_as_evenodd_compound_path(tmp_path):
    def draw_ring(draw):
        draw.ellipse((14, 14, 82, 82), fill=0)
        draw.ellipse((34, 34, 62, 62), fill=255)

    input_path = save_shape(tmp_path / "ring.png", draw_ring)
    output_path = tmp_path / "ring.svg"

    stats = vectorize_bw_to_svg(input_path, output_path, {"min_area": 8, "smooth": 1.0})
    svg = output_path.read_text(encoding="utf-8")

    assert stats["path_count"] == 1
    assert stats["contour_count"] == 2
    assert 'fill-rule="evenodd"' in svg
    assert svg.count("M ") >= 2


def test_letter_o_like_shape_keeps_inner_hole(tmp_path):
    def draw_o(draw):
        draw.rectangle((18, 14, 78, 82), fill=0)
        draw.rectangle((36, 30, 60, 66), fill=255)

    input_path = save_shape(tmp_path / "letter-o.png", draw_o)
    output_path = tmp_path / "letter-o.svg"

    stats = vectorize_bw_to_svg(input_path, output_path, {"min_area": 8})
    svg = output_path.read_text(encoding="utf-8")

    assert stats["path_count"] == 1
    assert stats["contour_count"] == 2
    assert svg.count("M ") >= 2


def test_min_area_filters_small_noise_paths(tmp_path):
    def draw_noisy(draw):
        draw.rectangle((24, 24, 72, 72), fill=0)
        for point in [(4, 4), (8, 10), (86, 6), (90, 88), (12, 86)]:
            x, y = point
            draw.rectangle((x, y, x + 2, y + 2), fill=0)

    input_path = save_shape(tmp_path / "noisy.png", draw_noisy)
    loose_output = tmp_path / "loose.svg"
    strict_output = tmp_path / "strict.svg"

    loose_stats = vectorize_bw_to_svg(input_path, loose_output, {"min_area": 1, "smooth": 0})
    strict_stats = vectorize_bw_to_svg(input_path, strict_output, {"min_area": 8, "smooth": 0})

    assert loose_stats["path_count"] > strict_stats["path_count"]
    assert strict_stats["path_count"] == 1
    assert strict_stats["removed_small_contours"] >= 5


def test_smooth_parameter_reduces_detail_without_removing_thin_line(tmp_path):
    def draw_line(draw):
        points = [(8, 48), (18, 42), (28, 51), (38, 43), (48, 52), (58, 44), (68, 50), (88, 48)]
        draw.line(points, fill=0, width=3)

    input_path = save_shape(tmp_path / "thin-line.png", draw_line)
    detailed_output = tmp_path / "detailed.svg"
    smooth_output = tmp_path / "smooth.svg"

    detailed_stats = vectorize_bw_to_svg(input_path, detailed_output, {"min_area": 3, "smooth": 0})
    smooth_stats = vectorize_bw_to_svg(input_path, smooth_output, {"min_area": 3, "smooth": 4.0})

    detailed_svg = detailed_output.read_text(encoding="utf-8")
    smooth_svg = smooth_output.read_text(encoding="utf-8")
    assert detailed_stats["path_count"] >= 1
    assert smooth_stats["path_count"] >= 1
    assert count_line_commands(smooth_svg) < count_line_commands(detailed_svg)


def test_invert_handles_white_shape_on_black_background(tmp_path):
    input_path = save_shape(
        tmp_path / "white-on-black.png",
        lambda draw: draw.rectangle((24, 20, 72, 76), fill=255),
        background=0,
    )
    output_path = tmp_path / "white-on-black.svg"

    stats = vectorize_bw_to_svg(input_path, output_path, {"invert": True, "min_area": 8})
    svg = output_path.read_text(encoding="utf-8")

    assert stats["path_count"] == 1
    assert "<path" in svg


def test_output_unit_mm_uses_mm_dimensions_and_print_settings(tmp_path):
    input_path = save_shape(
        tmp_path / "rect-mm.png",
        lambda draw: draw.rectangle((10, 10, 110, 50), fill=0),
        size=(120, 60),
    )
    output_path = tmp_path / "rect-mm.svg"

    stats = vectorize_bw_to_svg(
        input_path,
        output_path,
        {"output_unit": "mm", "output_width_mm": 60, "canvas_padding_mm": 2},
    )
    svg = output_path.read_text(encoding="utf-8")

    assert 'width="64mm"' in svg
    assert 'height="34mm"' in svg
    assert "mm" in svg
    assert "viewBox" in svg
    assert 'transform="translate(' in svg
    assert stats["print_settings"]["output_unit"] == "mm"
    assert stats["print_settings"]["width_mm"] == 64


def test_output_unit_px_uses_px_dimensions(tmp_path):
    input_path = save_shape(tmp_path / "rect-px.png", lambda draw: draw.rectangle((10, 20, 86, 76), fill=0))
    output_path = tmp_path / "rect-px.svg"

    stats = vectorize_bw_to_svg(input_path, output_path, {"output_unit": "px"})
    svg = output_path.read_text(encoding="utf-8")

    assert 'width="96px"' in svg
    assert 'height="96px"' in svg
    assert stats["print_settings"]["output_unit"] == "px"


def test_background_white_adds_background_rect(tmp_path):
    input_path = save_shape(tmp_path / "white-bg.png", lambda draw: draw.rectangle((20, 20, 76, 76), fill=0))
    output_path = tmp_path / "white-bg.svg"

    vectorize_bw_to_svg(input_path, output_path, {"background": "white"})
    svg = output_path.read_text(encoding="utf-8")

    assert '<g id="background">' in svg
    assert "<rect" in svg
    assert 'fill="#ffffff"' in svg


def test_background_transparent_does_not_add_background_rect(tmp_path):
    input_path = save_shape(tmp_path / "transparent-bg.png", lambda draw: draw.rectangle((20, 20, 76, 76), fill=0))
    output_path = tmp_path / "transparent-bg.svg"

    vectorize_bw_to_svg(input_path, output_path, {"background": "transparent"})
    svg = output_path.read_text(encoding="utf-8")

    assert '<g id="background">' not in svg
    assert "<rect" not in svg


def test_vectorize_color_flat_to_svg_generates_color_layers(tmp_path):
    image = Image.new("RGB", (120, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 48, 68), fill="#e53935")
    draw.ellipse((64, 18, 106, 60), fill="#fdd835")
    input_path = tmp_path / "color-logo.png"
    output_path = tmp_path / "color.svg"
    image.save(input_path)

    stats = vectorize_color_flat_to_svg(
        input_path,
        output_path,
        {"mode": "color_flat", "color_count": 3, "remove_background": True, "min_area": 8},
    )
    svg = output_path.read_text(encoding="utf-8")

    assert output_path.exists()
    assert stats["mode"] == "color_flat"
    assert stats["color_count"] >= 2
    assert len(stats["colors"]) >= 2
    assert 'id="color-layer-' in svg
    assert 'fill="#' in svg
    assert "<path" in svg
    assert "<image" not in svg
    assert "base64" not in svg
    assert "viewBox" in svg
    validate_svg_output(output_path)


def test_color_count_parameter_limits_color_layers(tmp_path):
    image = Image.new("RGB", (100, 80), "white")
    draw = ImageDraw.Draw(image)
    colors = ["#e53935", "#43a047", "#1e88e5", "#fdd835"]
    for index, color in enumerate(colors):
        x = 8 + index * 22
        draw.rectangle((x, 18, x + 14, 62), fill=color)
    input_path = tmp_path / "many-colors.png"
    image.save(input_path)

    two_stats = vectorize_color_flat_to_svg(input_path, tmp_path / "two.svg", {"color_count": 2, "remove_background": True})
    four_stats = vectorize_color_flat_to_svg(input_path, tmp_path / "four.svg", {"color_count": 5, "remove_background": True})

    assert two_stats["color_count"] <= 2
    assert four_stats["color_count"] >= two_stats["color_count"]


def test_color_min_area_filters_small_fragments(tmp_path):
    image = Image.new("RGB", (100, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((18, 18, 78, 62), fill="#1e88e5")
    for point in [(4, 4), (92, 6), (8, 70)]:
        x, y = point
        draw.rectangle((x, y, x + 1, y + 1), fill="#e53935")
    input_path = tmp_path / "color-noise.png"
    image.save(input_path)

    stats = vectorize_color_flat_to_svg(input_path, tmp_path / "strict-color.svg", {"color_count": 4, "min_area": 8})

    assert stats["path_count"] >= 1
    assert stats["removed_small_contours"] >= 1
