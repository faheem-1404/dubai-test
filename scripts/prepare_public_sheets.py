"""Recreate local test inputs from published comparisons. Never uploads data."""
from pathlib import Path
import urllib.request

import pymupdf

DEST = Path(__file__).resolve().parents[1] / "Test Drawings"
SOURCES = [
    ("https://webcast.ottawa.ca/plan/All_Image%20Referencing_Zoning%20Bylaw%20Amendment%20Application_Image%20Reference_2025-05-30%20-%20Planning%20Rationale%20Addendum%20-%20D02-02-25-0036.PDF", 5,
     {"Ottawa-Original": (32,30,114,155), "Ottawa-Revised": (138,30,220,155)}),
    ("https://citycouncil.richmond.ca/__shared/assets/_1_App_11671_CambieRd46606.pdf", 54,
     {"Richmond-Original": (23,177,95,310), "Richmond-Option-A": (96,177,168,310)}),
]


def prepare(url, number, crops):
    if all((DEST / (name+".png")).exists() for name in crops):
        print("Already present", *crops)
        return
    with urllib.request.urlopen(url, timeout=40) as response:
        data = response.read(64*1024*1024+1)
    if not data.startswith(b"%PDF-") or len(data)>64*1024*1024:
        raise ValueError("Unexpected response or document exceeds 64 MiB")
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[number-1]
        if abs(page.rect.width/page.rect.height-1224/1584) > .01:
            raise ValueError("Unexpected page size. Check the source.")
        scale = 1584/page.rect.height
        for name, coords in crops.items():
            path = DEST / (name+".png")
            if path.exists():
                continue
            rect = pymupdf.Rect(*(round(v*1584/340)/scale for v in coords))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=rect)
            with path.open("xb") as out:
                out.write(pix.tobytes("png"))
            print(path)


if __name__=="__main__":
    DEST.mkdir(exist_ok=True)
    failed=False
    for args in SOURCES:
        try:
            prepare(*args)
        except (ValueError, OSError, RuntimeError, IndexError) as exc:
            print(args[0], exc)
            failed=True
    raise SystemExit(int(failed))
