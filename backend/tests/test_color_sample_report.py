from PIL import Image, ImageDraw

from scripts.run_color_sample_report import run_report


def test_run_color_sample_report_generates_json_markdown_and_color_outputs(tmp_path):
    samples = tmp_path / "samples"
    good = samples / "color_good"
    good.mkdir(parents=True)
    image = Image.new("RGB", (180, 120), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 30, 70, 90), fill="#E53935")
    draw.ellipse((105, 28, 155, 78), fill="#1E88E5")
    image.save(good / "two_color.png")

    output = tmp_path / "color_report"
    report = run_report(samples, output)
    item = report["items"][0]

    assert report["total"] >= 1
    assert (output / "report.json").exists()
    assert (output / "report.md").exists()
    assert item["mode"] == "color_flat"
    assert item["status"] == "success"
    assert item["color_count"] >= 2
    assert item["svg_has_color_layers"] is True
    assert item["preview_has_color_pixels"] is True
    assert item["pdf_generated"] is True
    assert item["stats"]["mode"] == "color_flat"
    assert len(item["colors"]) >= 2
