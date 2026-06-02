import re


def optimize_svg(svg: str) -> str:
    return re.sub(r"\s+", " ", svg).replace("> <", ">\n<").strip() + "\n"
