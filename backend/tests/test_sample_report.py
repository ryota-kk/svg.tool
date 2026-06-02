from PIL import Image, ImageDraw

from scripts.run_sample_report import run_report


def test_run_sample_report_generates_json_and_markdown(tmp_path):
    samples = tmp_path / "samples"
    good = samples / "good"
    good.mkdir(parents=True)
    image = Image.new("RGB", (360, 320), "white")
    ImageDraw.Draw(image).ellipse((100, 80, 260, 240), fill="black")
    image.save(good / "black_logo.png")

    output = tmp_path / "sample_report"
    report = run_report(samples, output)

    assert report["total"] == 1
    assert report["success"] == 1
    assert (output / "report.json").exists()
    assert (output / "report.md").exists()
    assert (output / "good" / "black_logo" / "processed.png").exists()
    assert (output / "good" / "black_logo" / "result.svg").exists()
    assert (output / "good" / "black_logo" / "preview.png").exists()
    assert (output / "good" / "black_logo" / "result.pdf").exists()
    assert report["items"][0]["pdf_status"] == "success"
