"""Fetch public filings only. Never uploads sheets or contacts a model."""
import json
from pathlib import Path
import sys
import urllib.request
import pymupdf
import numpy as np
import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.sheet_review import compare, describe

FOLDER = ROOT / "Test Drawings" / "Milton"
FILES = {
    "April.pdf": "https://www.miltonma.gov/DocumentCenter/View/3458/7-9-Pleasant-Street---Draft-Site-Plan-for-new-parking-area-on-adjacent-lot-472023",
    "January.pdf": "https://www.miltonma.gov/DocumentCenter/View/6394/18-163---7-9-Pleasant-Street---Site-Plan-rev-2---11924",
    "Change-memo.pdf": "https://www.miltonma.gov/DocumentCenter/View/6275/20240111_7-9-Pleasant-and-672-Randolph-Ave-Memo-to-Planning-Board",
}


def fetch(name, url):
    target = FOLDER / name
    if not target.exists():
        with urllib.request.urlopen(url, timeout=25) as response:
            content = response.read(50*1024*1024 + 1)
        if not content.startswith(b"%PDF-") or len(content)>50*1024*1024:
            raise ValueError("Invalid or oversized download: " + name)
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= len(doc) <= 30:
                raise ValueError("Unexpected document: " + name)
        with target.open("xb") as out:
            out.write(content)
    print(target, flush=True)


def render(page, size):
    factor = min(4, size / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width), json.loads(describe(page)) if size==2400 else {}


def main():
    FOLDER.mkdir(exist_ok=True)
    for name, url in FILES.items():
        fetch(name, url)
    candidates = []
    with pymupdf.open(FOLDER/"April.pdf") as first, pymupdf.open(FOLDER/"January.pdf") as last:
        if max(len(first),len(last))>15:
            raise ValueError("Check page counts before comparing")
        a,b = [[render(p,900) for p in doc] for doc in (first,last)]
        for i, left in enumerate(a):
            for j, right in enumerate(b):
                try:
                    r=compare(left,right)
                except ValueError:
                    continue
                if r["total"]:
                    candidates.append((r.get("landmarks",0),i,j))
        results=[]
        for _,i,j in sorted(candidates,reverse=True)[:5]:
            try:
                r=compare(render(first[i],2400),render(last[j],2400))
            except ValueError:
                continue
            if not r["total"]:
                continue
            print("April page",i+1,"/ January page",j+1,"candidate regions",r["total"])
            r.pop("image")
            results.append(dict(april=i+1,january=j+1,review=r))
        (FOLDER/"matches.json").write_text(json.dumps(dict(sources=FILES,matches=results),indent=2),encoding="utf-8")
        if not results:
            raise ValueError("No reliable changed pair. Compare manually with Register sheets.")
        print("Verify sheet numbers, page content and the change memo before interpreting candidates.")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,RuntimeError) as error:
        sys.exit(str(error))
