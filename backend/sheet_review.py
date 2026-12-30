"""Local sheet comparison. All distances are rendered pixels, never site units."""
import base64
from collections import Counter
import io
import json
import re
import struct

try:
    import cv2 as cv
except ImportError:
    cv = None  # type: ignore[assignment]
import numpy as np
from PIL import Image, ImageFilter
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
    if cv is not None:
        gray = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_GRAYSCALE)
    else:
        with Image.open(io.BytesIO(data)) as im:
            gray = np.asarray(im.convert("L"), dtype=np.uint8)
    if gray is None or min(gray.shape) < 32:
        raise ValueError
    return gray, json.loads(record.get("analysis", "{}"))


ALIGN = "Cannot establish a reliable match. Check the sheet pair or use Register sheets with three shared landmarks."


def _warp_affine(img, mat, size, fill=0):
    w, h = size
    if cv is not None:
        return cv.warpAffine(img, np.asarray(mat, dtype=np.float64), (w, h), borderValue=fill)
    full = np.vstack([np.asarray(mat, dtype=np.float64), [0.0, 0.0, 1.0]])
    try:
        inv = np.linalg.inv(full)[:2]
    except np.linalg.LinAlgError:
        return np.full((h, w), fill, dtype=img.dtype)
    coeffs = tuple(inv.ravel().tolist())
    out = Image.fromarray(img).transform(
        (w, h), Image.Transform.AFFINE, coeffs, resample=Image.Resampling.BILINEAR, fillcolor=fill
    )
    return np.asarray(out, dtype=img.dtype)


def _blur(arr, radius=1.5):
    if cv is not None:
        return cv.GaussianBlur(arr.astype(np.float32), (0, 0), radius)
    im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(radius=radius)), dtype=np.float32)


def _grad_mag(img):
    f = img.astype(np.float32)
    g = np.zeros_like(f)
    gx = f[1:-1, 2:] - f[1:-1, :-2]
    gy = f[2:, 1:-1] - f[:-2, 1:-1]
    g[1:-1, 1:-1] = np.hypot(gx, gy)
    return g


def _dilate_binary(mask, radius):
    if radius <= 0:
        return (mask > 0).astype(np.uint8)
    k = 2 * radius + 1
    m = (mask > 0).astype(np.int32)
    p = np.pad(m, ((radius, radius), (0, 0)), mode="constant")
    cs = np.cumsum(np.pad(p, ((1, 0), (0, 0)), mode="constant"), axis=0)
    v = (cs[k:] - cs[:-k]) > 0
    p2 = np.pad(v.astype(np.int32), ((0, 0), (radius, radius)), mode="constant")
    cs2 = np.cumsum(np.pad(p2, ((0, 0), (1, 0)), mode="constant"), axis=1)
    return ((cs2[:, k:] - cs2[:, :-k]) > 0).astype(np.uint8)


def _connected_components_with_stats(mask):
    if cv is not None:
        _, labels, regions, _ = cv.connectedComponentsWithStats(mask)
        return labels, regions
    h, w = mask.shape
    bw = (mask > 0).astype(np.uint8)
    parent = []
    runs = []  # (y, x0, x1, run_id)
    prev_row = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            if ri < rj:
                parent[rj] = ri
            else:
                parent[ri] = rj

    for y in range(h):
        row = bw[y]
        if not row.any():
            prev_row = []
            continue
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
        cur_row = []
        p_idx = 0
        n_prev = len(prev_row)
        for k in range(0, len(edges), 2):
            x0, x1 = int(edges[k]), int(edges[k + 1])
            rid = len(parent)
            parent.append(rid)
            runs.append((y, x0, x1, rid))
            cur_row.append((x0, x1, rid))
            while p_idx < n_prev and prev_row[p_idx][1] < x0:
                p_idx += 1
            j = p_idx
            while j < n_prev and prev_row[j][0] <= x1:
                union(rid, prev_row[j][2])
                j += 1
        prev_row = cur_row

    labels = np.zeros((h, w), dtype=np.int32)
    root_to_id = {}
    stats = [[0, 0, w, h, int((bw == 0).sum())]]  # background entry at index 0
    for y, x0, x1, rid in runs:
        root = find(rid)
        cid = root_to_id.get(root)
        if cid is None:
            cid = len(stats)
            root_to_id[root] = cid
            stats.append([x0, y, x1, y + 1, 0])  # [min_x, min_y, max_x, max_y, area]
        labels[y, x0:x1] = cid
        st = stats[cid]
        if x0 < st[0]:
            st[0] = x0
        if y < st[1]:
            st[1] = y
        if x1 > st[2]:
            st[2] = x1
        if y + 1 > st[3]:
            st[3] = y + 1
        st[4] += x1 - x0

    regions = np.zeros((len(stats), 5), dtype=np.int32)
    regions[0] = stats[0]
    for cid in range(1, len(stats)):
        min_x, min_y, max_x, max_y, area = stats[cid]
        regions[cid] = [min_x, min_y, max_x - min_x, max_y - min_y, area]
    return labels, regions


def _ncc(x, y):
    sx, sy = float(x.std()), float(y.std())
    if sx < 1e-5 or sy < 1e-5:
        return 0.0
    val = float(np.mean((x - x.mean()) * (y - y.mean())) / (sx * sy))
    return val if np.isfinite(val) else 0.0


def _score_dense(a, b, mat):
    h, w = a.shape
    aligned = _warp_affine(b, mat, (w, h), fill=255)
    valid = _warp_affine(np.full_like(b, 255), mat, (w, h), fill=0) == 255
    cov = float(valid.mean())
    if cov < 0.5:
        return 0.0, 0.0, cov, 1.0
    ve = valid.copy()
    ve[:5, :] = False
    ve[-5:, :] = False
    ve[:, :5] = False
    ve[:, -5:] = False
    for dy, dx in ((-4, 0), (4, 0), (0, -4), (0, 4)):
        ve &= np.roll(valid, (dy, dx), axis=(0, 1))
    if int(ve.sum()) < 200:
        return 0.0, 0.0, cov, 1.0
    ba = _blur(a, 1.5)
    bb = _blur(aligned, 1.5)
    va, vb = ba[ve], bb[ve]
    if float(va.std()) < 2.0 or float(vb.std()) < 2.0:
        return 0.0, 0.0, cov, 1.0
    ncc_blur = _ncc(va, vb)
    ga = _blur(_grad_mag(a), 1.5)
    gb = _blur(_grad_mag(aligned), 1.5)
    gva, gvb = ga[ve], gb[ve]
    if float(gva.std()) < 1.0 or float(gvb.std()) < 1.0:
        return 0.0, 0.0, cov, 1.0
    ncc_grad = _ncc(gva, gvb)
    old = (a < 185).astype(np.uint8)
    new = (aligned < 185).astype(np.uint8)
    radius = max(2, round(max(h, w) / 1000))
    if cv is not None:
        kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
        added = valid & (new > 0) & (cv.dilate(old, kernel) == 0)
        removed = valid & (old > 0) & (cv.dilate(new, kernel) == 0)
    else:
        added = valid & (new > 0) & (_dilate_binary(old, radius) == 0)
        removed = valid & (old > 0) & (_dilate_binary(new, radius) == 0)
    ink = int(((old | new).astype(bool) & valid).sum())
    delta_ratio = float((added | removed).sum()) / ink if ink else 1.0
    return ncc_blur, ncc_grad, cov, delta_ratio


def _fft_coarse_shifts(a, b):
    h, w = a.shape
    scale = min(1.0, 800.0 / max(h, w))
    sh, sw = max(32, int(round(h * scale))), max(32, int(round(w * scale)))
    if cv is not None:
        a_s = cv.resize(a, (sw, sh), interpolation=cv.INTER_AREA if scale < 1 else cv.INTER_LINEAR)
        b_s = cv.resize(b, (sw, sh), interpolation=cv.INTER_AREA if scale < 1 else cv.INTER_LINEAR)
    else:
        a_s = np.asarray(Image.fromarray(a).resize((sw, sh), Image.Resampling.BILINEAR))
        b_s = np.asarray(Image.fromarray(b).resize((sw, sh), Image.Resampling.BILINEAR))
    win = np.outer(np.hanning(sh), np.hanning(sw)).astype(np.float32)
    max_y, max_x = int(sh * 0.35), int(sw * 0.35)
    mask = np.zeros((sh, sw), dtype=bool)
    mask[:max_y + 1, :max_x + 1] = True
    mask[:max_y + 1, -max_x:] = True
    mask[-max_y:, :max_x + 1] = True
    mask[-max_y:, -max_x:] = True
    shifts = [(0.0, 0.0)]
    for fa_img, fb_img in (
        (_blur(_grad_mag(a_s), 1.5), _blur(_grad_mag(b_s), 1.5)),
        (_blur(a_s, 1.5), _blur(b_s, 1.5)),
    ):
        za = (fa_img - fa_img.mean()) * win
        zb = (fb_img - fb_img.mean()) * win
        cross = np.fft.rfft2(za) * np.conj(np.fft.rfft2(zb))
        corr = np.fft.irfft2(cross / np.power(np.abs(cross) + 1e-6, 0.5), s=(sh, sw))
        idx = np.unravel_index(np.argmax(np.where(mask, corr, -1e30)), (sh, sw))
        dy, dx = int(idx[0]), int(idx[1])
        if dy > sh // 2:
            dy -= sh
        if dx > sw // 2:
            dx -= sw
        shifts.append((dx / scale, dy / scale))
    return shifts


def _register_dense(a, b):
    if float(a.std()) < 2.0 or float(b.std()) < 2.0:
        raise ValueError(ALIGN)
    h, w = a.shape
    bh, bw = b.shape
    sx, sy = w / bw, h / bh
    s0 = min(sx, sy) if abs(sx - sy) > 0.15 * max(sx, sy) else 0.5 * (sx + sy)

    ds = min(1.0, 500.0 / max(h, w))
    sh, sw = max(32, int(round(h * ds))), max(32, int(round(w * ds)))
    bsh, bsw = max(32, int(round(bh * ds))), max(32, int(round(bw * ds)))
    if cv is not None:
        a_d = cv.resize(a, (sw, sh), interpolation=cv.INTER_AREA if ds < 1 else cv.INTER_LINEAR)
        b_d = cv.resize(b, (bsw, bsh), interpolation=cv.INTER_AREA if ds < 1 else cv.INTER_LINEAR)
    else:
        a_d = np.asarray(Image.fromarray(a).resize((sw, sh), Image.Resampling.BILINEAR))
        b_d = np.asarray(Image.fromarray(b).resize((bsw, bsh), Image.Resampling.BILINEAR))
    ba_d = _blur(a_d, 1.5)
    ga_d = _blur(_grad_mag(a_d), 1.5)

    def make_mat(tx, ty, deg, sc, scale_factor=1.0):
        rad = np.deg2rad(deg)
        c, s = np.cos(rad) * sc, np.sin(rad) * sc
        cx, cy = (bw * scale_factor) / 2.0, (bh * scale_factor) / 2.0
        tx_c = cx - (c * cx - s * cy) + tx * scale_factor
        ty_c = cy - (s * cx + c * cy) + ty * scale_factor
        return np.array([[c, -s, tx_c], [s, c, ty_c]], dtype=np.float64)

    def fast_obj(tx, ty, deg, sc):
        mat_d = make_mat(tx, ty, deg, sc, ds)
        aligned = _warp_affine(b_d, mat_d, (sw, sh), fill=255)
        valid = _warp_affine(np.full_like(b_d, 255), mat_d, (sw, sh), fill=0) == 255
        if float(valid.mean()) < 0.5:
            return -1e9
        ve = valid.copy()
        ve[:4, :] = False
        ve[-4:, :] = False
        ve[:, :4] = False
        ve[:, -4:] = False
        if int(ve.sum()) < 150:
            return -1e9
        bb_d = _blur(aligned, 1.5)
        n1 = _ncc(ba_d[ve], bb_d[ve])
        gb_d = _blur(_grad_mag(aligned), 1.5)
        n2 = _ncc(ga_d[ve], gb_d[ve])
        return 0.5 * n1 + 0.5 * n2

    best_params = (0.0, 0.0, 0.0, s0)
    best_obj = -1e9
    for dx, dy in _fft_coarse_shifts(a, b):
        obj = fast_obj(dx, dy, 0.0, s0)
        if obj > best_obj:
            best_obj = obj
            best_params = (dx, dy, 0.0, s0)

    tx, ty, deg, sc = best_params
    if best_obj > 0.15:
        for step_t, step_d, step_s in ((2.0, 0.6, 0.01), (0.8, 0.25, 0.004), (0.3, 0.1, 0.0015)):
            for idx_p, step in ((0, step_t), (1, step_t), (2, step_d), (3, step_s)):
                for delta in (-step, step):
                    p = [tx, ty, deg, sc]
                    p[idx_p] += delta
                    if abs(p[2]) > 5.0 or not (s0 * 0.90 <= p[3] <= s0 * 1.10):
                        continue
                    obj = fast_obj(*p)
                    if obj > best_obj + 1e-4:
                        best_obj = obj
                        tx, ty, deg, sc = p

    candidates = [make_mat(tx, ty, deg, sc, 1.0)]

    # When OpenCV is available, also try ECC Euclidean refinement initialized from coarse shift
    if cv is not None and best_obj > 0.15:
        try:
            b_scaled = b if b.shape == a.shape else cv.resize(b, (w, h), interpolation=cv.INTER_LINEAR)
            sx_e, sy_e = w / bw, h / bh
            warp_init = np.array([[1.0, 0.0, -tx], [0.0, 1.0, -ty]], dtype=np.float32)
            _, wmat = cv.findTransformECC(
                _blur(a, 1.5),
                _blur(b_scaled, 1.5),
                warp_init,
                cv.MOTION_EUCLIDEAN,
                (cv.TERM_CRITERIA_EPS | cv.TERM_CRITERIA_COUNT, 150, 1e-4),
            )
            inv = cv.invertAffineTransform(wmat).astype(np.float64)
            if b.shape != a.shape:
                inv = inv @ np.array([[sx_e, 0.0, 0.0], [0.0, sy_e, 0.0], [0.0, 0.0, 1.0]])
            candidates.append(inv)
        except Exception:
            pass

    best_mat = None
    best_metrics = (0.0, 0.0, 0.0, 1.0)
    for cand in candidates:
        if not np.isfinite(cand).all():
            continue
        metrics = _score_dense(a, b, cand)
        if 0.5 * metrics[0] + 0.5 * metrics[1] > 0.5 * best_metrics[0] + 0.5 * best_metrics[1]:
            best_mat = cand
            best_metrics = metrics

    ncc_blur, ncc_grad, cov, delta_ratio = best_metrics
    if best_mat is None or cov < 0.5 or ncc_blur < 0.45 or ncc_grad < 0.32 or delta_ratio > 0.55:
        raise ValueError(ALIGN)
    est_err = round(float(max(0.5, min(2.0, 2.0 * (1.0 - ncc_grad)))), 2)
    return best_mat, dict(method="Automatic", landmarks=0, error=est_err)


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
    if cv is not None:
        detector = cv.SIFT_create(nfeatures=4000, contrastThreshold=.025)
        p, f = detector.detectAndCompute(a, None)
        q, g = detector.detectAndCompute(b, None)
        if min(len(p), len(q)) >= 12 and f is not None and g is not None:
            matches = {}
            for pair in cv.BFMatcher().knnMatch(g, f, k=2):
                if len(pair) == 2 and pair[0].distance < .75 * pair[1].distance:
                    matches.setdefault(pair[0].trainIdx, pair[0].queryIdx)
            if len(matches) >= 12:
                src = np.float32([q[i].pt for i in matches.values()])
                dst = np.float32([p[i].pt for i in matches])
                mat, mask = cv.estimateAffinePartial2D(src, dst, method=cv.RANSAC, ransacReprojThreshold=3)
                if mat is not None and mask is not None:
                    ok = mask.ravel().astype(bool)
                    if ok.sum() >= 10:
                        points = dst[ok]
                        spread = cv.contourArea(cv.convexHull(points)) / (h*w)
                        err = np.linalg.norm(src[ok] @ mat[:, :2].T + mat[:, 2] - points, axis=1)
                        if ok.mean() >= .32 and spread >= .05 and np.median(err) <= 2:
                            return mat, dict(method="Automatic", landmarks=int(ok.sum()), error=round(float(np.median(err)), 2))
    return _register_dense(a, b)


def word_mask(gray, meta):
    mask = np.zeros_like(gray)
    h, w = gray.shape
    for x, y, u, v, *_ in meta.get("words", [])[:12000] + meta.get("annotations", [])[:3000]:
        x0, y0 = max(0, int(x*w) - 1), max(0, int(y*h) - 1)
        x1, y1 = min(w, int(u*w) + 2), min(h, int(v*h) + 2)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 255
    return mask


def compare(left, right, manual=None, hide_text=True, margin=0, side="right"):
    a, am = left
    b, bm = right
    h, w = a.shape
    mat, stats = register(a, b, manual)

    def warp(img, fill=0):
        return _warp_affine(img, mat, (w, h), fill=fill)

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
    if cv is not None:
        kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2*radius+1,)*2)
        added = valid & (new > 0) & (cv.dilate(old, kernel) == 0)
        removed = valid & (old > 0) & (cv.dilate(new, kernel) == 0)
    else:
        added = valid & (new > 0) & (_dilate_binary(old, radius) == 0)
        removed = valid & (old > 0) & (_dilate_binary(new, radius) == 0)
    ink = int(((old | new).astype(bool) & valid).sum())
    delta = (added | removed).astype("uint8")
    stats["weak_overlap"] = bool(ink and delta.sum() / ink > .6)
    if stats["weak_overlap"] and manual is None:
        raise ValueError(ALIGN)
    k = max(7, int(max(h,w)/100)*2+1)
    dilated_delta = cv.dilate(delta, np.ones((k,k), np.uint8)) if cv is not None else _dilate_binary(delta, k // 2)
    labels, regions = _connected_components_with_stats(dilated_delta)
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
    base = 155 + (a // 3)
    if cv is not None:
        overlay = cv.cvtColor(base, cv.COLOR_GRAY2BGR)
        overlay[~valid] = (234,225,217)
        overlay[added] = (90,140,0)
        overlay[removed] = (55,35,220)
        png_b64 = base64.b64encode(cv.imencode(".png", overlay)[1]).decode()
    else:
        overlay = np.stack([base, base, base], axis=-1)
        overlay[~valid] = (217, 225, 234)
        overlay[added] = (0, 140, 90)
        overlay[removed] = (220, 35, 55)
        buf = io.BytesIO()
        Image.fromarray(overlay, mode="RGB").save(buf, format="PNG")
        png_b64 = base64.b64encode(buf.getvalue()).decode()
    text = {}
    for group in ("numeric", "title", "label"):
        before, after = [Counter(row[4] for row in meta.get("words", []) if row[5]==group) for meta in (am,bm)]
        text[group] = [list((before-after).elements())[:30], list((after-before).elements())[:30]]
    return dict(**stats, width=w, height=h, tolerance=radius, changes=changes[:500], total=len(changes),
                transform=mat.tolist(), text=text, ink=ink,
                sources=[dict(words=len(meta.get("words", [])), limited=meta.get("limited", False),
                              primitives=meta.get("primitives", {})) for meta in (am,bm)],
                image="data:image/png;base64,"+png_b64)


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
