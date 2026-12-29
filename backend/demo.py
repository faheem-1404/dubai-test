"""Entirely fictional fixtures for the competition's left-to-right driveway story."""
from pathlib import Path
import pymupdf


def make_pdf(path: Path, title: str, lines: list[str], side: str | None = None):
    doc = pymupdf.open()
    page = doc.new_page(width=640, height=460)
    ink = (0.08, 0.20, 0.18)
    page.insert_text((35, 32), 'PLOTLINE / FICTIONAL DEMONSTRATION', fontsize=9, color=ink)
    page.insert_text((35, 62), title, fontsize=17, color=ink)
    for i, line in enumerate(lines):
        page.insert_text((35, 86 + i * 16), line, fontsize=10, color=ink)
    if side:
        page.draw_rect(pymupdf.Rect(90, 180, 550, 345), color=(0.45, 0.55, 0.51), fill=(0.96, 0.97, 0.94))
        page.draw_rect(pymupdf.Rect(220, 212, 420, 315), color=ink, fill=(0.86, 0.90, 0.85))
        page.insert_text((263, 267), 'PROPOSED BUILDING', fontsize=9, color=ink)
        page.draw_rect(pymupdf.Rect(55, 365, 585, 405), color=(0.75, 0.79, 0.76), fill=(0.93, 0.94, 0.92))
        page.insert_text((264, 390), 'PUBLIC ROAD', fontsize=9, color=ink)
        x = 140 if side == 'left' else 495
        page.draw_rect(pymupdf.Rect(x - 20, 310, x + 20, 375), color=(0.65, 0.43, 0.16), fill=(0.94, 0.85, 0.65))
        page.insert_text((x - 30, 300), 'DRIVEWAY', fontsize=8, color=ink)
        page.insert_text((95, 171), 'PLOT BOUNDARY / CONCEPTUAL DIAGRAM - NOT TO SCALE', fontsize=8, color=ink)
    page.insert_text((35, 440), 'Synthetic sample. No real project, authority response or approval. | Page 1', fontsize=8, color=ink)
    doc.save(path)
    doc.close()


FIXTURES = [
    ('baseline', 'Site plan - revision A', ['Drawing A-101 revision A', 'Driveway location: left side of plot.'], 'left'),
    ('revised', 'Site plan - revision B', ['Drawing A-101 revision B', 'Driveway location: right side of plot.'], 'right'),
    ('road', 'Road interface drawing', ['Drawing R-201 revision A', 'References drawing A-101 revision A.', 'Driveway location: left side of plot.'], 'left'),
    ('utility', 'Utility coordination letter', ['Fictional utility coordination record - not an NOC', 'References drawing A-101 revision A.', 'Review relates to the earlier driveway location only.'], None),
]
