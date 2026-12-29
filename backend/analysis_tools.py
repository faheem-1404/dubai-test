"""Local extraction and visual comparison for the review workspace."""
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageOps


def extract(page):
    text = page.get_text()
    if text.strip() or not page.get_images():
        return text, "pdf"
    if page.rect.get_area() * (150 / 72) ** 2 > 16_000_000:
        return text, "manual"
    try:
        recognized = page.get_textpage_ocr(
            language="eng", dpi=150, full=True,
            tessdata=str(Path(__file__).parent / "ocr_data"),
        )
        return page.get_text(textpage=recognized), "ocr"
    except RuntimeError:
        return text, "manual"


def difference(old_path, new_path, page_number):
    images = []
    with pymupdf.open(old_path) as old, pymupdf.open(new_path) as new:
        if not 1 <= page_number <= min(len(old), len(new)):
            raise ValueError("Choose a page present in both plans.")
        first, second = old[page_number - 1], new[page_number - 1]
        if first.rect != second.rect:
            raise ValueError("Page sizes differ. Inspect these sheets side by side.")
        scale = min(2, 1500 / max(first.rect.width, first.rect.height, 1))
        for page in (first, second):
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
            images.append(Image.frombytes("L", (pix.width, pix.height), pix.samples))
    delta = ImageChops.difference(*images).point(lambda v: 255 if v > 18 else 0)
    result = ImageOps.colorize(images[1], "#68736d", "white")
    result.paste("#ce4627", mask=delta)
    buffer = BytesIO()
    result.save(buffer, format="PNG")
    return buffer.getvalue()
