"""Local sheet comparison. All distances are rendered pixels, never site units."""
import base64
from collections import Counter
import json
import re
import struct

try:
    import cv2 as cv
except ImportError:
    cv = None  # type: ignore[assignment]
import numpy as np
import pymupdf as pdf


def describe(page):
    rect = page.rect
    words, counts = [], Counter()
    annotations = []
    geometry = []
    def bounds(shape):
        box = pdf.Rect(shape) * page.rotation_matrix
        return [round(t / size, 6) for t, size in zip(box, [rect.width, rect.height]*2)]
    for annot in page.annots():
        if len(annotations) < 1500:
            annotations.append(bounds(annot.rect))
    for x, y, u, v, word, *_ in page.get_text("words"):
        box = pdf.Rect(x, y, u, v) * page.rotation_matrix
        if not box.intersects(rect):
            continue
        coords = [round(t / size, 6) for t, size in zip(box, [rect.width, rect.height]*2)]
        edge = coords[0] > .72 or coords[1] > .82
        if edge and re.fullmatch(r"revision|drawn|checked|date|sheet|approved|scale|project|drawing", word.strip(":."), re.I):
            kind = "title"
        elif re.fullmatch(r"[+-]?\d[\d.,]*(?:mm|cm|m|ft|['°\"])?", word, re.I):
            kind = "numeric"
        else:
            kind = "label"
        words.append([*coords, word[:100], kind])
        if len(words) >= 12000:
            break
    for path in page.get_cdrawings():
        layer = path.get("layer") or ""
        if re.search(r"(?:^|[-_ ])(?:dim[s]?|dimensions?|anno|annotation[s]?|text|title|notes?)(?:$|[-_ ])", layer, re.I):
            if len(annotations) < 3000:
                annotations.append(bounds(path["rect"]))
            continue
        if len(geometry) < 8000 and path["items"]:
            geometry.append([*bounds(path["rect"]),path["items"][0][0]])
        for item in path["items"]:
            counts[item[0]] += 1
    return json.dumps(dict(words=words, geometry=geometry, annotations=annotations, primitives=dict(counts), limited=len(words) >= 12000 or len(geometry) >= 8000 or len(annotations) >= 1500))


def decode(record):
    prefix = "data:image/png;base64,"
    value = record["image"]
    if not value.startswith(prefix):
        raise ValueError
    data = base64.b64decode(value[len(prefix):], validate=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24 or max(struct.unpack(">II", data[16:24])) > 2402:
        raise ValueError
    if cv is None:
        raise ValueError("Raster sheet registration requires OpenCV (available in local desktop mode).")
    gray = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_GRAYSCALE)
    if gray is None or min(gray.shape) < 32:
        raise ValueError
    return gray, json.loads(record.get("analysis", "{}"))


ALIGN = "Cannot establish a reliable match. Check the sheet pair or use Register sheets with three shared landmarks."


def register(a, b, manual=None):
    h, w = a.shape
    if manual is not None:
        m, n, x, y, residual = map(float, manual)
        scale = w / b.shape[1]
        mat = np.array([[m*scale, -n*scale, x*w/1000], [n*scale, m*scale, y*w/1000]])
        if not np.isfinite(mat).all() or not 0 <= residual <= 10 or not .05 < np.hypot(m,n) < 20:
            raise ValueError(ALIGN)
        return mat, dict(method="Landmarks", error=round(residual*w/1000, 2))
    if np.array_equal(a, b):
        return np.eye(2, 3), dict(method="Identical images", error=0)
    detector = cv.SIFT_create(nfeatures=4000, contrastThreshold=.025)
    p, f = detector.detectAndCompute(a, None)
    q, g = detector.detectAndCompute(b, None)
    if min(len(p), len(q)) < 12:
        raise ValueError(ALIGN)
    matches = {}
    for first, second in cv.BFMatcher().knnMatch(g, f, k=2):
        if first.distance < .75 * second.distance:
            matches.setdefault(first.trainIdx, first.queryIdx)
    if len(matches) < 12:
        raise ValueError(ALIGN)
    src = np.float32([q[i].pt for i in matches.values()])
    dst = np.float32([p[i].pt for i in matches])
    mat, mask = cv.estimateAffinePartial2D(src, dst, method=cv.RANSAC, ransacReprojThreshold=3)
    if mat is None:
        raise ValueError(ALIGN)
    ok = mask.ravel().astype(bool)
    points = dst[ok]
    spread = cv.contourArea(cv.convexHull(points)) / (h*w)
    err = np.linalg.norm(src[ok] @ mat[:, :2].T + mat[:, 2] - points, axis=1)
    if ok.sum() < 10 or ok.mean() < .32 or spread < .05 or np.median(err) > 2:
        raise ValueError(ALIGN)
    return mat, dict(method="Automatic", landmarks=int(ok.sum()), error=round(float(np.median(err)), 2))


def word_mask(gray, meta):
    mask = np.zeros_like(gray)
    h, w = gray.shape
    for x, y, u, v, *_ in meta.get("words", [])[:12000] + meta.get("annotations", [])[:3000]:
        cv.rectangle(mask, (int(x*w)-1, int(y*h)-1), (int(u*w)+1, int(v*h)+1), 255, -1)
    return mask


def compare(left, right, manual=None, hide_text=True, margin=0, side="right"):
    a, am = left
    b, bm = right
    h, w = a.shape
    mat, stats = register(a, b, manual)

    def warp(img, fill=0):
        return cv.warpAffine(img, mat, (w, h), borderValue=fill)

    valid = warp(np.full_like(b, 255)) == 255
    stats["coverage"] = round(float(valid.mean())*100, 1)
    if valid.mean() < .5:
        raise ValueError(ALIGN)
    if hide_text:
        valid &= (word_mask(a, am) == 0) & (warp(word_mask(b, bm)) == 0)
    if margin:
        if side == "right":
            valid[:, int(w*(1-margin/100)):] = False
        else:
            valid[int(h*(1-margin/100)):, :] = False
    aligned = warp(b, 255)
    old, new = [(im < 185).astype("uint8") for im in (a, aligned)]
    radius = max(2, round(max(h,w)/1000), int(np.ceil(stats["error"])))
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2*radius+1,)*2)
    added = valid & (new > 0) & (cv.dilate(old, kernel) == 0)
    removed = valid & (old > 0) & (cv.dilate(new, kernel) == 0)
    ink = int(((old | new).astype(bool) & valid).sum())
    delta = (added | removed).astype("uint8")
    stats["weak_overlap"] = bool(ink and delta.sum() / ink > .6)
    if stats["weak_overlap"] and manual is None:
        raise ValueError(ALIGN)
    k = max(7, int(max(h,w)/100)*2+1)
    _, labels, regions, _ = cv.connectedComponentsWithStats(cv.dilate(delta, np.ones((k,k), np.uint8)))
    plus, minus = [np.bincount(labels[m], minlength=len(regions)) for m in (added, removed)]
    changes = []
    for i, (x,y,r,s,_) in enumerate(regions[1:].tolist(), 1):
        count = int(plus[i]+minus[i])
        if count < max(12, h*w/100000):
            continue
        kind = "Reworked" if min(plus[i], minus[i]) > .15*count else "Added" if plus[i] > minus[i] else "Removed"
        nearby = list(dict.fromkeys(t for l,top,u,v,t,c in am.get("words", []) if c=="label"
                                  and x-50 <= l*w <= x+r+50 and y-50 <= top*h <= y+s+50))[:5]
        paths = Counter(t for l,top,u,v,t in am.get("geometry", [])[:8000]
                        if x <= (l+u)*w/2 <= x+r and y <= (top+v)*h/2 <= y+s)
        changes.append(dict(paths=dict(paths), kind=kind, pixels=count, box=[x,y,r,s], labels=nearby))
    changes.sort(key=lambda c: -c["pixels"])
    overlay = cv.cvtColor(155 + (a//3), cv.COLOR_GRAY2BGR)
    overlay[~valid] = (234,225,217)
    overlay[added] = (90,140,0)
    overlay[removed] = (55,35,220)
    text = {}
    for group in ("numeric", "title", "label"):
        before, after = [Counter(row[4] for row in meta.get("words", []) if row[5]==group) for meta in (am,bm)]
        text[group] = [list((before-after).elements())[:30], list((after-before).elements())[:30]]
    return dict(**stats, width=w, height=h, tolerance=radius, changes=changes[:500], total=len(changes),
                transform=mat.tolist(), text=text, ink=ink,
                sources=[dict(words=len(meta.get("words", [])), limited=meta.get("limited", False),
                              primitives=meta.get("primitives", {})) for meta in (am,bm)],
                image="data:image/png;base64,"+base64.b64encode(cv.imencode(".png",overlay)[1]).decode())


def citation(db, project, rid):
    row = db.execute("SELECT payload FROM project_records WHERE project_id=? AND kind='requirement' AND id=?",
                     (project, rid)).fetchone()
    if not row:
        return None
    req = json.loads(row[0])
    if req.get("status") != "Confirmed":
        return None
    doc = db.execute("SELECT filename,file_path FROM v2_documents WHERE project_id=? AND role='supporting' AND id=?",
                     (project, req.get("attachment"))).fetchone()
    if not doc or not doc[1]:
        return None
    page = int(req.get("page") or 1)
    quote = " ".join(str(req.get("evidence") or "").split())
    if len(quote) < 12 or len(quote) > 2000:
        return None
    with pdf.open(doc[1]) as source:
        if not 1 <= page <= len(source) or quote not in " ".join(source[page-1].get_text().split()):
            return None
    return dict(title=req["title"], document=doc[0], attachment=req["attachment"], page=page, quote=quote)
