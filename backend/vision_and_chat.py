"""Plotline Vision, Dubai Red-Cloud Diff, Multi-File Pack Intake & Copilot Chat.

All deterministic features (image inspection, Dubai ZA-DC-T-120 red/yellow cloud
detection, scalloped red-cloud diff export, multi-file pack classification, and
local grounded Copilot answers) work 100% offline with zero API keys.
Optional cloud LLMs (DeepSeek, Groq, Gemini + Gemini Vision) run only when the
user explicitly selects a configured provider.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import math
import os
import re
import zipfile
from typing import Any

import httpx
import numpy as np
import pymupdf as fitz
from PIL import Image, ImageDraw

from backend import ai_provider, sheet_review

REV_PATTERN = re.compile(r"\b(REV[-_\s]?\d+[A-Z]?|R0?\d+[A-Z]?|ISSUE\s*\d+|V\d+(?:\.\d+)?)\b", re.IGNORECASE)
DRAWING_NO_PATTERN = re.compile(r"\b([A-Z]{1,3}-\d{2,4}(?:-[A-Z0-9]{2,4})?)\b")
PLOT_NO_PATTERN = re.compile(r"\b(?:PLOT\s*(?:NO\.?|#)?\s*[:\-]?\s*)(\d{4,8})\b", re.IGNORECASE)


def _bytes_to_pil(data: bytes, filename: str, page_number: int = 1) -> tuple[Image.Image, str]:
    """Decode PNG/JPEG or render page 1 of a PDF to an RGB PIL Image + extracted text."""
    lower = (filename or "").lower()
    extracted_text = ""
    if lower.endswith(".pdf") or data[:4] == b"%PDF":
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            idx = max(0, min(len(doc) - 1, page_number - 1))
            page = doc[idx]
            extracted_text = page.get_text("text") or ""
            pix = page.get_pixmap(dpi=150, alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            return im, extracted_text
        finally:
            doc.close()
    im = Image.open(io.BytesIO(data)).convert("RGB")
    return im, extracted_text


def _detect_dubai_revision_clouds(im: Image.Image) -> dict[str, Any]:
    """Detect red (proposed) and yellow (approved stamped) revision clouds per Dubai ZA-DC-T-120."""
    # Downsample for fast deterministic scan
    thumb = im.copy()
    thumb.thumbnail((1200, 1200))
    arr = np.asarray(thumb, dtype=np.int16)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    total = max(1, arr.shape[0] * arr.shape[1])

    red_mask = (r > 165) & (g < 95) & (b < 95) & ((r - np.maximum(g, b)) > 65)
    yellow_mask = (r > 195) & (g > 175) & (b < 110) & ((np.minimum(r, g) - b) > 70)

    red_px = int(red_mask.sum())
    yellow_px = int(yellow_mask.sum())
    red_pct = round(100.0 * red_px / total, 3)
    yellow_pct = round(100.0 * yellow_px / total, 3)

    return {
        "red_cloud_detected": red_px >= 120,
        "red_pixel_count": red_px,
        "red_coverage_pct": red_pct,
        "yellow_cloud_detected": yellow_px >= 120,
        "yellow_pixel_count": yellow_px,
        "yellow_coverage_pct": yellow_pct,
        "standard_ref": "Dubai DDA ZA-DC-T-120 (Red = Proposed changes, Yellow = Latest Approved Stamped)",
    }


def _call_gemini_vision(im: Image.Image, prompt: str) -> tuple[str | None, str | None]:
    """Optional Gemini Vision call using the active session or env Gemini API key."""
    key = ai_provider._runtime_key_for("gemini") or os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None, "Gemini API key not configured in Settings."
    model = ai_provider._runtime_model_for("gemini") or os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

    # Resize image cleanly for fast vision inference
    work = im.copy()
    work.thumbnail((1600, 1600))
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=86)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
            ]
        }],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1200},
    }
    try:
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return None, f"Gemini Vision HTTP {resp.status_code}"
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            return text.strip(), None
    except Exception as exc:
        return None, str(exc)


def analyze_drawing_image(
    data: bytes,
    filename: str,
    provider: str = "auto",
    page_number: int = 1,
) -> dict[str, Any]:
    """Analyze a PNG, JPEG, or PDF drawing for metadata, Dubai clouds, and optional Gemini Vision extraction."""
    im, pdf_text = _bytes_to_pil(data, filename, page_number=page_number)
    w, h = im.size
    clouds = _detect_dubai_revision_clouds(im)

    combined_text = f"{filename}\n{pdf_text}"
    rev_matches = list(dict.fromkeys(m.group(1).upper() for m in REV_PATTERN.finditer(combined_text)))
    drw_matches = list(dict.fromkeys(m.group(1).upper() for m in DRAWING_NO_PATTERN.finditer(combined_text)))
    plot_matches = list(dict.fromkeys(m.group(1) for m in PLOT_NO_PATTERN.finditer(combined_text)))
    if not plot_matches:
        # Check filename for 6-8 digit Dubai plot numbers (e.g. Setting-out-2814016.jpg)
        fn_plot = re.search(r"(\d{6,8})", filename or "")
        if fn_plot:
            plot_matches.append(fn_plot.group(1))

    lower_fn = (filename or "").lower()
    inferred_role = "unspecified"
    if any(k in lower_fn for k in ("orig", "base", "r01", "rev01", "rev-01", "approved")):
        inferred_role = "likely_baseline"
    elif any(k in lower_fn for k in ("rev", "option", "new", "proposed", "r02", "mod")):
        inferred_role = "likely_revised"

    revision_detected = rev_matches[0] if rev_matches else None
    missing_revision_label = revision_detected is None

    vision_result: dict[str, Any] | None = None
    vision_note = "Local pixel & metadata inspection only (configure Gemini in Settings for AI Vision title-block reading)."
    if provider in ("auto", "gemini"):
        prompt = (
            "You are a Dubai building-permit engineering assistant. Inspect this architectural/site drawing image "
            "and return ONLY valid JSON with these exact keys: "
            "plot_no, location, project_title, drawing_no, revision, plot_dimensions_m, road_width_m, "
            "authority_stamp, consultant, revision_clouds_visible, key_elements (array of strings), summary. "
            "If a field is not clearly legible in the image, set it to null. Never invent values."
        )
        raw_text, err = _call_gemini_vision(im, prompt)
        if raw_text:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
            try:
                parsed = json.loads(cleaned)
                if isinstance(parsed, dict):
                    vision_result = parsed
                    vision_note = "Gemini Vision title-block & drawing extraction completed (draft — engineer confirmation required)."
                    if not revision_detected and parsed.get("revision"):
                        revision_detected = str(parsed["revision"])
                        missing_revision_label = False
                    if not plot_matches and parsed.get("plot_no"):
                        plot_matches.append(str(parsed["plot_no"]))
                    if not drw_matches and parsed.get("drawing_no"):
                        drw_matches.append(str(parsed["drawing_no"]))
            except Exception:
                vision_result = {"summary": raw_text[:800]}
                vision_note = "Gemini Vision responded with unstructured notes (engineer confirmation required)."
        elif err and provider == "gemini":
            vision_note = f"Gemini Vision unavailable: {err}. Showing local deterministic analysis."

    guidance: list[str] = []
    if missing_revision_label:
        guidance.append(
            "No R01/R02 or REV code found in the file. You can still compare any two PNG/JPEG sheets in the Drawing Viewer — "
            "simply confirm which sheet is Baseline and which is Revised."
        )
    if clouds["red_cloud_detected"]:
        guidance.append("Red revision highlight/cloud markings detected on this sheet (aligned with Dubai DDA ZA-DC-T-120 proposed-change convention).")
    else:
        guidance.append("No red revision clouds detected yet. Use 'Generate Dubai Red-Cloud Diff' below after uploading two sheets to auto-cloud every change.")
    if not clouds["yellow_cloud_detected"]:
        guidance.append("No yellow approved-stamped revision clouds detected (required on approved reference drawings per Dubai ZA-DC-T-120).")

    return {
        "filename": filename,
        "width": w,
        "height": h,
        "orientation": "landscape" if w >= h else "portrait",
        "is_raster": not ((filename or "").lower().endswith(".pdf") or data[:4] == b"%PDF"),
        "plot_numbers": plot_matches,
        "drawing_numbers": drw_matches,
        "revision_detected": revision_detected,
        "missing_revision_label": missing_revision_label,
        "inferred_role": inferred_role,
        "dubai_clouds": clouds,
        "vision_extracted": vision_result,
        "vision_status": "vision_assisted_draft_requires_engineer_confirmation" if vision_result else "local_deterministic_only",
        "vision_note": vision_note,
        "guidance": guidance,
    }


def _draw_scalloped_cloud(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, color=(210, 32, 32), width=3):
    """Draw a Dubai engineering-style scalloped revision cloud around [x0, y0, x1, y1]."""
    pad = 8
    x0, y0 = max(2, x0 - pad), max(2, y0 - pad)
    x1, y1 = x1 + pad, y1 + pad
    step = max(14, min(26, int(min(x1 - x0, y1 - y0) / 3)))
    r = max(6, step // 2)

    # Top edge arcs
    x = x0
    while x < x1:
        nx = min(x1, x + step)
        draw.arc([x, y0 - r, nx, y0 + r], start=180, end=360, fill=color, width=width)
        x = nx
    # Bottom edge arcs
    x = x0
    while x < x1:
        nx = min(x1, x + step)
        draw.arc([x, y1 - r, nx, y1 + r], start=0, end=180, fill=color, width=width)
        x = nx
    # Left edge arcs
    y = y0
    while y < y1:
        ny = min(y1, y + step)
        draw.arc([x0 - r, y, x0 + r, ny], start=90, end=270, fill=color, width=width)
        y = ny
    # Right edge arcs
    y = y0
    while y < y1:
        ny = min(y1, y + step)
        draw.arc([x1 - r, y, x1 + r, ny], start=270, end=90, fill=color, width=width)
        y = ny


def generate_red_cloud_diff(
    baseline_rec: dict[str, Any],
    current_rec: dict[str, Any],
    max_clouds: int = 12,
    manual: list[float] | None = None,
) -> dict[str, Any]:
    """Run Plotline sheet_review.compare and render Dubai ZA-DC-T-120 Red Revision Clouds onto the revised sheet."""
    cmp_res = sheet_review.compare(sheet_review.decode(baseline_rec), sheet_review.decode(current_rec), manual)

    # Decode current sheet image
    raw_img = current_rec["image"]
    b64_part = raw_img.split(",", 1)[1] if "," in raw_img else raw_img
    im = Image.open(io.BytesIO(base64.b64decode(b64_part))).convert("RGB")
    w, h = im.size

    # Add a clean footer legend bar
    footer_h = 36
    canvas = Image.new("RGB", (w, h + footer_h), (255, 255, 255))
    canvas.paste(im, (0, 0))
    draw = ImageDraw.Draw(canvas)

    changes = cmp_res.get("changes", [])
    drawn_regions: list[dict[str, Any]] = []
    for idx, ch in enumerate(changes[:max_clouds], start=1):
        bx, by, bw, bh = ch["box"]
        x0, y0, x1, y1 = int(bx), int(by), int(bx + bw), int(by + bh)
        _draw_scalloped_cloud(draw, x0, y0, x1, y1, color=(205, 28, 36), width=3)
        tag = f"C{idx}"
        tx, ty = max(4, x0 - 4), max(4, y0 - 18)
        draw.rectangle([tx, ty, tx + 26, ty + 16], fill=(205, 28, 36))
        draw.text((tx + 4, ty + 2), tag, fill=(255, 255, 255))
        drawn_regions.append({
            "tag": tag,
            "kind": ch.get("kind", "Changed"),
            "pixels": ch.get("pixels", 0),
            "box": ch.get("box"),
        })

    # Footer banner
    draw.rectangle([0, h, w, h + footer_h], fill=(16, 27, 49))
    draw.text(
        (8, h + 11),
        f"PLOTLINE · ZA-DC-T-120 RED-CLOUD · {len(drawn_regions)}/{len(changes)} CHANGES",
        fill=(255, 255, 255),
    )

    out_buf = io.BytesIO()
    canvas.save(out_buf, format="PNG")
    out_b64 = "data:image/png;base64," + base64.b64encode(out_buf.getvalue()).decode("ascii")

    return {
        "image": out_b64,
        "method": cmp_res.get("method", "Automatic"),
        "landmarks": cmp_res.get("landmarks", 0),
        "error": cmp_res.get("error", 0),
        "coverage": cmp_res.get("coverage", 0),
        "total_changes": len(changes),
        "clouded_regions": drawn_regions,
        "standard": "Dubai DDA ZA-DC-T-120 (Proposed modifications clouded in RED)",
    }


def _scan_pdf_text_stale(text: str, active_revision: str, baseline_revision: str | None) -> dict[str, Any]:
    """Check whether extracted PDF text cites an older revision instead of active_revision."""
    active_norm = (active_revision or "").strip().upper().replace(" ", "")
    matches: list[dict[str, Any]] = []
    stale_count = 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        for m in REV_PATTERN.finditer(s):
            cited = m.group(1).strip().upper().replace(" ", "")
            # Ignore generic "ISSUE 3" in submission standards unless it looks like R01/REV-06
            if cited.startswith("ISSUE"):
                continue
            is_stale = bool(active_norm and cited != active_norm)
            if is_stale:
                stale_count += 1
                low = s.lower()
                auth = (
                    "DEWA (Utilities NOC)" if any(k in low for k in ("dewa", "water", "11kv", "cable", "pipe", "utility"))
                    else "RTA (Roads & Right-of-Way)" if any(k in low for k in ("rta", "road", "driveway", "kerb", "access"))
                    else "Responsible Authority"
                )
                matches.append({
                    "status": "stale",
                    "cited_revision": cited,
                    "excerpt": s[:140],
                    "recommended_authority": auth,
                })
    return {
        "verdict": "stale_reference_detected" if stale_count > 0 else "no_stale_reference",
        "matches": matches,
    }


def scan_submission_pack(
    files: list[tuple[str, bytes]],
    active_revision: str,
    baseline_revision: str | None = None,
) -> dict[str, Any]:
    """Classify and cross-check a multi-file submission folder in one shot."""
    items: list[dict[str, Any]] = []
    stale_total = 0
    missing_rev_total = 0
    drawings_count = 0

    for fname, raw in files:
        lower = (fname or "").lower()
        is_pdf = lower.endswith(".pdf") or raw[:4] == b"%PDF"
        is_img = lower.endswith((".png", ".jpg", ".jpeg"))
        text = ""
        page_count = 1
        if is_pdf:
            try:
                doc = fitz.open(stream=raw, filetype="pdf")
                page_count = len(doc)
                text = "\n".join(doc[i].get_text("text") or "" for i in range(min(12, len(doc))))
                doc.close()
            except Exception:
                text = ""

        hay = f"{fname}\n{text[:3000]}".lower()
        # Classify document
        if any(k in hay for k in ("submission required drawings", "submission standards", "za-dc-t-120", "schedule of drawings")):
            category = "Dubai Submission Standard / Checklist"
            whom = "Reference only (Dubai Municipality / DDA)"
        elif any(k in hay for k in ("dewa", "electricity and water", "dn300", "11kv", "water main", "cable corridor")):
            category = "DEWA Utility NOC / Correspondence"
            whom = "DEWA Infrastructure NOC Team"
        elif any(k in hay for k in ("rta", "roads and transport", "right-of-way", "kerb", "driveway noc")):
            category = "RTA Roads / Right-of-Way NOC"
            whom = "RTA Right-of-Way & Access Liaison"
        elif is_img or any(k in hay for k in ("setting out", "site plan", "baseline", "revised", "floor plan", "proposed building")):
            category = "Site Plan / Architectural Drawing"
            whom = "Lead Architect / Permit Engineer"
            drawings_count += 1
        else:
            category = "Supporting Document"
            whom = "Project Coordinator"

        status = "checked"
        evidence = ""
        stale_matches: list[dict[str, Any]] = []

        if is_pdf and text.strip():
            scan = _scan_pdf_text_stale(text, active_revision, baseline_revision)
            stale_matches = [m for m in scan.get("matches", []) if m.get("status") == "stale"]
            if scan.get("verdict") == "stale_reference_detected":
                status = "stale_reference"
                stale_total += 1
                first = stale_matches[0] if stale_matches else {}
                evidence = f"Cites older revision {first.get('cited_revision', '?')} (active: {active_revision}) — {first.get('excerpt', '')[:120]}"
                if first.get("recommended_authority"):
                    whom = first["recommended_authority"]
            elif category == "Dubai Submission Standard / Checklist":
                status = "reference"
                evidence = f"{page_count} page(s) · Official submission standard / revision-clouding reference."
            else:
                revs = list(dict.fromkeys(m.group(1).upper() for m in REV_PATTERN.finditer(f"{fname}\n{text[:1500]}")))
                evidence = f"{page_count} page(s) · Revisions found: {', '.join(revs[:3]) if revs else 'none detected'}."
        elif is_img:
            info = analyze_drawing_image(raw, fname, provider="local")
            clouds = info["dubai_clouds"]
            cloud_txt = "Red cloud detected" if clouds["red_cloud_detected"] else "No red cloud detected"
            if info["missing_revision_label"]:
                status = "missing_revision_label"
                missing_rev_total += 1
                evidence = f"{info['width']}×{info['height']} px · No R01/R02 label in filename · {cloud_txt}."
            else:
                status = "checked"
                evidence = f"{info['width']}×{info['height']} px · Rev {info['revision_detected']} · {cloud_txt}."
        else:
            status = "manual_review"
            evidence = "Unsupported or unreadable text format — review manually."

        items.append({
            "filename": fname,
            "category": category,
            "status": status,
            "whom_to_ask": whom,
            "evidence": evidence,
            "stale_count": len(stale_matches),
        })

    return {
        "active_revision": active_revision,
        "total_files": len(files),
        "drawings_count": drawings_count,
        "stale_documents": stale_total,
        "missing_revision_labels": missing_rev_total,
        "ready_for_submission": stale_total == 0 and len(files) > 0,
        "items": items,
        "disclaimer": "Pre-submission consistency scan only. Final applicability and permit decisions belong to RTA, DEWA, and Dubai Municipality.",
    }


def _call_openai_compat_chat(provider: str, messages: list[dict[str, str]]) -> tuple[str | None, str | None]:
    """Call DeepSeek or Groq chat completions with the active session/env key."""
    key = ai_provider._runtime_key_for(provider)
    if provider == "deepseek":
        key = key or os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        model = ai_provider._runtime_model_for("deepseek") or os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    elif provider == "groq":
        key = key or os.getenv("GROQ_API_KEY", "").strip()
        base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
        model = ai_provider._runtime_model_for("groq") or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    else:
        return None, f"Unsupported provider '{provider}'."

    if not key:
        return None, f"{provider.upper()} API key is not configured in Settings."

    endpoint = f"{base_url}/chat/completions" if base_url.endswith("/v1") else f"{base_url}/v1/chat/completions"
    try:
        with httpx.Client(timeout=45.0) as client:
            r = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "temperature": 0.2, "max_tokens": 900},
            )
            if r.status_code != 200:
                return None, f"{provider.upper()} HTTP {r.status_code}"
            data = r.json()
            return data["choices"][0]["message"]["content"].strip(), None
    except Exception as exc:
        return None, str(exc)


def _call_gemini_chat(system_prompt: str, user_prompt: str, attached_image_b64: str | None = None) -> tuple[str | None, str | None]:
    key = ai_provider._runtime_key_for("gemini") or os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None, "Gemini API key is not configured in Settings."
    model = ai_provider._runtime_model_for("gemini") or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    parts: list[dict[str, Any]] = [{"text": f"{system_prompt}\n\n{user_prompt}"}]
    if attached_image_b64:
        b64 = attached_image_b64.split(",", 1)[1] if "," in attached_image_b64 else attached_image_b64
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    try:
        with httpx.Client(timeout=45.0) as client:
            r = client.post(url, json={"contents": [{"parts": parts}], "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900}})
            if r.status_code != 200:
                return None, f"Gemini HTTP {r.status_code}"
            data = r.json()
            return data["candidates"][0]["content"]["parts"][0]["text"].strip(), None
    except Exception as exc:
        return None, str(exc)


def _local_grounded_reply(ctx: dict[str, Any], message: str, lang: str) -> str:
    """Deterministic, 100% offline grounded engineering response in English or Arabic."""
    q = (message or "").lower()
    is_ar = lang == "ar" or bool(re.search(r"[\u0600-\u06FF]", message or ""))
    proj = ctx.get("project_name", "Project")
    active = ctx.get("active_revision") or "No active revision"
    baseline = ctx.get("baseline_revision") or "None"
    changes = ctx.get("changes", [])
    findings = ctx.get("open_findings", [])
    stale = ctx.get("stale_documents", [])
    sheets = ctx.get("saved_sheets", [])
    impact = ctx.get("impact_summary", {})

    if any(k in q for k in ("stale", "noc", "old", "letter", "dewa", "rta", "who", "ask", "قديم", "شهادة", "ممانعة", "ديوا", "هيئة", "من")):
        if is_ar:
            lines = [f"ملخص المراسلات والجهات المطلوب مخاطبتها — {proj} ({active}):"]
            if findings:
                lines.append(f"• يوجد {len(findings)} ملاحظة مفتوحة تتطلب تأكيداً قبل التقديم:")
                for f in findings[:5]:
                    hay = f"{f.get('discipline','')} {f.get('title','')} {f.get('reason','')}".lower()
                    auth = "هيئة كهرباء ومياه دبي (DEWA)" if any(w in hay for w in ("util", "water", "elec", "dewa", "pipe", "11kv")) else "هيئة الطرق والمواصلات (RTA)"
                    reason_sfx = f" — {f['reason']}" if f.get("reason") else ""
                    lines.append(f"  - {f['title']} → راجع {auth}{reason_sfx}")
            else:
                lines.append("• لا توجد ملاحظات مفتوحة مسجلة على النسخة النشطة حالياً.")
            if stale:
                lines.append(f"• تم رصد {len(stale)} مستند داعم يشير إلى نسخة أقدم: " + ", ".join(f"{d['title']} ({d['referenced_revision']})" for d in stale[:4]))
            lines.append("\nتنبيه: قرار صلاحية شهادة عدم الممانعة يعود حصراً للجهة الحكومية المختصة.")
            return "\n".join(lines)

        lines = [f"Pre-Submission Checklist & Who to Ask — {proj} ({active}):"]
        if findings:
            lines.append(f"• {len(findings)} open finding(s) require review before Dubai Municipality submission:")
            for f in findings[:5]:
                hay = f"{f.get('discipline','')} {f.get('title','')} {f.get('reason','')}".lower()
                auth = "DEWA (Infrastructure NOC)" if any(w in hay for w in ("util", "water", "elec", "dewa", "pipe", "11kv")) else "RTA (Right-of-Way & Access)"
                reason_sfx = f" — {f['reason']}" if f.get("reason") else ""
                lines.append(f"  - {f['title']} → Ask {auth}{reason_sfx}")
        else:
            lines.append("• No open engineering findings are currently flagged on the active revision.")
        if stale:
            lines.append(f"• {len(stale)} supporting document(s) still cite an earlier revision: " + ", ".join(f"{d['title']} ({d['referenced_revision']})" for d in stale[:4]))
        else:
            lines.append("• No stale supporting documents are currently registered. Drop any older RTA/DEWA PDF in Overview → Multi-File Submission Pack Intake.")
        lines.append("\nNote: Plotline does not issue official approvals — the relevant authority decides final applicability.")
        return "\n".join(lines)

    if any(k in q for k in ("change", "diff", "move", "compare", "png", "sheet", "تغي", "مقارن", "مدخل")):
        if is_ar:
            lines = [f"**التغييرات المرصودة — {proj} ({baseline} ← {active}):**"]
            if changes:
                for c in changes[:5]:
                    tag = " [تعديل غير مُعلن]" if c.get("undeclared") else ""
                    lines.append(f"- **{c.get('element', 'عنصر')}**{tag}: {c.get('summary', '')}")
            else:
                lines.append("- لم تُرصد تغييرات هندسية متجهية بعد بين النسخة المرجعية والنسخة النشطة.")
            if sheets:
                lines.append(f"- يوجد **{len(sheets)}** لوحة مخطط محفوظة (PNG/JPEG/PDF): " + ", ".join(sheets[:4]) + ". يمكنك إنشاء مخطط السحب الحمراء (ZA-DC-T-120) من صفحة المخططات.")
            return "\n".join(lines)

        lines = [f"**Detected Changes — {proj} ({baseline} → {active}):**"]
        if changes:
            for c in changes[:5]:
                tag = " [UNDECLARED]" if c.get("undeclared") else ""
                lines.append(f"- **{c.get('element', 'Element')}**{tag}: {c.get('summary', '')}")
        else:
            lines.append("- No vector geometry changes detected yet between baseline and active revision.")
        if sheets:
            lines.append(f"- **{len(sheets)} saved visual sheet(s)** (PNG/JPEG/PDF): " + ", ".join(sheets[:4]) + ". Open Drawings → Dubai Red-Cloud Diff Exporter to highlight every visual change.")
        return "\n".join(lines)

    # Default comprehensive executive summary
    if is_ar:
        lines = [
            f"**ملخص حالة المشروع — {proj}**",
            f"- **النسخة النشطة:** {active} (المرجعية: {baseline})",
            f"- **التغييرات الهندسية المكتشفة:** {len(changes)}",
            f"- **الملاحظات المفتوحة قبل التقديم:** {len(findings)}",
            f"- **المستندات الداعمة القديمة:** {len(stale)}",
            f"- **لوحات المخططات المحفوظة (PNG/PDF):** {len(sheets)}",
        ]
        if impact:
            for k, v in list(impact.items())[:4]:
                lines.append(f"- **{k}:** {v}")
        lines.append("\nاسألني مثلاً: *ما الذي تغيّر؟* أو *من الجهة التي يجب مخاطبتها (RTA أم DEWA)؟* أو *هل توجد شهادات عدم ممانعة قديمة؟*")
        return "\n".join(lines)

    lines = [
        f"**Project Readiness Summary — {proj}**",
        f"- **Active Revision:** {active} (Baseline: {baseline})",
        f"- **Detected Geometry Changes:** {len(changes)}",
        f"- **Open Pre-Submission Findings:** {len(findings)}",
        f"- **Stale Supporting Documents:** {len(stale)}",
        f"- **Saved Drawing Sheets (PNG/JPEG/PDF):** {len(sheets)}",
    ]
    if impact:
        for k, v in list(impact.items())[:4]:
            lines.append(f"- **{k}:** {v}")
    lines.append("\nTry asking: *What changed?*, *Which NOCs are stale?*, or *Who needs to be asked — RTA or DEWA?*")
    return "\n".join(lines)


def run_copilot_chat(
    ctx: dict[str, Any],
    message: str,
    history: list[dict[str, str]],
    provider: str = "deterministic_fallback",
    lang: str = "en",
    attached_image_b64: str | None = None,
) -> dict[str, Any]:
    """Run conversational Plotline Copilot grounded in the project's live engineering state."""
    is_ar = lang == "ar" or bool(re.search(r"[\u0600-\u06FF]", message or ""))
    citations = ctx.get("citations", [])[:6]
    suggested = (
        [
            "ما الذي تغيّر في هذه النسخة؟",
            "من الجهة التي يجب مخاطبتها (RTA أم DEWA)؟",
            "هل توجد شهادات عدم ممانعة قديمة؟",
            "لخّص حالة الجاهزية قبل التقديم لبلدية دبي",
        ]
        if is_ar
        else [
            "What changed in this revision?",
            "Who needs to be asked — RTA or DEWA?",
            "Which earlier NOCs or drawings are stale?",
            "Summarize what is missing before Dubai Municipality submission",
        ]
    )

    # Local deterministic mode
    if not provider or provider == "deterministic_fallback":
        return {
            "reply": _local_grounded_reply(ctx, message, lang),
            "provider": "deterministic_fallback",
            "mode": "local_deterministic",
            "used_vision": False,
            "citations": citations,
            "suggested_prompts": suggested,
            "disclaimer": (
                "فحص محلي حتمي من بيانات المشروع فقط. القرار التنظيمي النهائي يعود للجهة المختصة."
                if is_ar
                else "Local deterministic response grounded in project records only. Final authority approval is always required."
            ),
        }

    system_prompt = (
        "You are Plotline Copilot, a Dubai pre-submission building-permit engineering assistant. "
        "Answer ONLY using the grounded project JSON provided below. Never invent measurements, depths, "
        "approvals, or legal clauses. Clearly state when subsurface depth or evidence is missing, and remind "
        "the engineer that Plotline does not issue official RTA, DEWA, or Dubai Municipality approvals. "
        + ("Respond in clear Modern Standard Arabic suitable for Dubai engineers." if is_ar else "Respond concisely in clear English.")
        + "\n\nGROUNDED PROJECT STATE:\n"
        + json.dumps({k: v for k, v in ctx.items() if k != "citations"}, ensure_ascii=False)[:6500]
    )

    reply_text: str | None = None
    err: str | None = None
    used_vision = False

    if provider == "gemini":
        used_vision = bool(attached_image_b64)
        hist_txt = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in history[-6:])
        user_prompt = (f"Recent conversation:\n{hist_txt}\n\n" if hist_txt else "") + f"User question: {message}"
        reply_text, err = _call_gemini_chat(system_prompt, user_prompt, attached_image_b64=attached_image_b64)
    elif provider in ("deepseek", "groq"):
        msgs = [{"role": "system", "content": system_prompt}]
        for m in history[-6:]:
            role = "assistant" if m.get("role") == "assistant" else "user"
            msgs.append({"role": role, "content": str(m.get("content", ""))[:1200]})
        msgs.append({"role": "user", "content": message})
        reply_text, err = _call_openai_compat_chat(provider, msgs)
    else:
        err = f"Unknown provider: {provider}"

    if not reply_text:
        fallback = _local_grounded_reply(ctx, message, lang)
        prefix = (
            f"*(تعذّر الاتصال بـ {provider.upper()}: {err} — تم التبديل إلى الفحص المحلي)*\n\n"
            if is_ar
            else f"*({provider.upper()} unavailable: {err} — showing local grounded check)*\n\n"
        )
        return {
            "reply": prefix + fallback,
            "provider": "deterministic_fallback",
            "mode": "local_fallback_after_error",
            "used_vision": False,
            "citations": citations,
            "suggested_prompts": suggested,
            "disclaimer": "Fallback to local deterministic engine.",
        }

    return {
        "reply": reply_text,
        "provider": provider,
        "mode": "live_llm_vision" if used_vision else "live_llm",
        "used_vision": used_vision,
        "citations": citations,
        "suggested_prompts": suggested,
        "disclaimer": (
            f"إجابة مساعدة عبر {provider.upper()} استناداً إلى سجلات المشروع — تتطلب مراجعة المهندس."
            if is_ar
            else f"AI-assisted response via {provider.upper()} grounded in project records — engineer confirmation required."
        ),
    }


def build_presubmission_bundle(
    project_name: str,
    project_id: str,
    active_code: str,
    passport_data: dict[str, Any],
    findings: list[dict[str, Any]],
    red_cloud_png_b64: str | None = None,
) -> bytes:
    """Build a single downloadable .zip Pre-Submission Bundle (Passport, Checklist CSV, EN/AR Drafts, Red-Cloud PNG)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Tamper-evident SHA-256 Readiness Passport JSON
        zf.writestr(
            "01_Readiness_Passport_SHA256.json",
            json.dumps(passport_data, indent=2, ensure_ascii=False),
        )

        # 2. Pre-Submission Checklist CSV (What changed · Evidence · Whom to ask)
        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(["Finding ID", "What Changed / Flagged", "Discipline", "Status", "Exact Source Evidence", "Whom to Ask"])
        for f in findings:
            hay = f"{f.get('discipline','')} {f.get('title','')} {f.get('reason_for_reassessment','')}".lower()
            whom = (
                "DEWA (Infrastructure NOC)"
                if any(w in hay for w in ("util", "water", "elec", "dewa", "pipe", "11kv"))
                else "RTA (Right-of-Way & Access)"
            )
            src = f"{f.get('source_document_name') or 'Active revision'} p.{f.get('source_page') or 1}"
            writer.writerow([
                f.get("id", ""),
                f.get("title") or f.get("condition_id") or f.get("id", ""),
                f.get("discipline", "general"),
                f.get("verification_status", "open"),
                src,
                whom,
            ])
        zf.writestr("02_Pre_Submission_Checklist.csv", csv_buf.getvalue())

        # 3. Bilingual RTA Clarification Draft
        rta_items = [
            f"- {f.get('title') or f.get('id')} ({f.get('reason_for_reassessment') or 'review required'})"
            for f in findings
            if not any(w in f"{f.get('discipline','')} {f.get('title','')}".lower() for w in ("util", "water", "elec", "dewa"))
        ] or ["- Confirm revised driveway / right-of-way alignment against active drawings."]
        rta_draft = (
            "[DRAFT ONLY — NOT AN OFFICIAL SUBMISSION OR AUTHORITY APPROVAL]\n\n"
            f"Subject: Pre-Submission Clarification Request — {project_name} ({active_code})\n"
            "To: Roads and Transport Authority (RTA) — Right-of-Way & Access Liaison\n"
            f"Passport SHA-256: {passport_data.get('bundle_sha256', '')}\n\n"
            "Dear RTA Team,\n"
            f"Prior to submitting updated revision {active_code} via Dubai Municipality Single Window, "
            "please confirm in writing whether earlier RTA Design/Construction NOC drawings remain valid "
            "or require reassessment under Administrative Resolution No. 273 of 2025:\n"
            + "\n".join(rta_items)
            + "\n\n---\n\n"
            "[مسودة فقط — ليست تقديماً رسمياً ولا موافقة حكومية]\n\n"
            f"الموضوع: طلب استيضاح قبل التقديم — {project_name} ({active_code})\n"
            "إلى: هيئة الطرق والمواصلات (RTA) — قسم حرم الطريق والمداخل\n"
            "السادة فريق هيئة الطرق والمواصلات المحترمين،\n"
            f"قبل تقديم النسخة المحدّثة ({active_code}) عبر النافذة الموحدة لبلدية دبي، يرجى التأكيد خطياً "
            "عمّا إذا كانت شهادة عدم الممانعة والمخططات السابقة لا تزال سارية أم تتطلب إعادة تقييم "
            "بموجب القرار الإداري رقم 273 لسنة 2025.\n"
        )
        zf.writestr("03_RTA_Clarification_Draft_EN_AR.txt", rta_draft)

        # 4. Bilingual DEWA Clarification Draft
        dewa_items = [
            f"- {f.get('title') or f.get('id')} ({f.get('reason_for_reassessment') or 'subsurface clearance unverified'})"
            for f in findings
            if any(w in f"{f.get('discipline','')} {f.get('title','')}".lower() for w in ("util", "water", "elec", "dewa"))
        ] or ["- Confirm subsurface water main / 11kV cable clearance and invert depth survey requirements."]
        dewa_draft = (
            "[DRAFT ONLY — NOT AN OFFICIAL SUBMISSION OR AUTHORITY APPROVAL]\n\n"
            f"Subject: Pre-Submission Utility NOC Check — {project_name} ({active_code})\n"
            "To: Dubai Electricity and Water Authority (DEWA) — Infrastructure NOC Liaison\n"
            f"Passport SHA-256: {passport_data.get('bundle_sha256', '')}\n\n"
            "Dear DEWA Team,\n"
            f"Following design revision {active_code}, Plotline flagged potential 2D proximity/overlap "
            "with utility corridors (vertical invert depth remains unverified in 2D plans). "
            "Please advise whether a revised DEWA Infrastructure NOC or trial-pit survey is required:\n"
            + "\n".join(dewa_items)
            + "\n\n---\n\n"
            "[مسودة فقط — ليست تقديماً رسمياً ولا موافقة حكومية]\n\n"
            f"الموضوع: استيضاح شهادة عدم الممانعة للمرافق — {project_name} ({active_code})\n"
            "إلى: هيئة كهرباء ومياه دبي (DEWA) — قسم شهادات عدم الممانعة للبنية التحتية\n"
            "السادة فريق هيئة كهرباء ومياه دبي المحترمين،\n"
            f"عقب التعديل الهندسي ({active_code})، رصد النظام تقارباً ثنائي الأبعاد مع مسارات المرافق "
            "(مع عدم التحقق من العمق الرأسي). يرجى الإفادة عمّا إذا كانت الموافقة السابقة لا تزال سارية "
            "أم يلزم تقديم طلب شهادة عدم ممانعة محدّث.\n"
        )
        zf.writestr("04_DEWA_Clarification_Draft_EN_AR.txt", dewa_draft)

        # 5. Optional Dubai ZA-DC-T-120 Red-Cloud Diff PNG (when 2+ sheets exist)
        if red_cloud_png_b64:
            raw_b64 = red_cloud_png_b64.split(",", 1)[1] if "," in red_cloud_png_b64 else red_cloud_png_b64
            zf.writestr("05_Dubai_ZA-DC-T-120_RedCloud_Diff.png", base64.b64decode(raw_b64))

        # 6. Manifest README
        manifest = (
            f"PLOTLINE PRE-SUBMISSION BUNDLE — {project_name} ({project_id})\n"
            f"Active Revision: {active_code}\n"
            f"Passport Short Code: {passport_data.get('short_code', '')}\n"
            f"Bundle SHA-256: {passport_data.get('bundle_sha256', '')}\n\n"
            "Included Files:\n"
            "  01_Readiness_Passport_SHA256.json   — Tamper-evident EN/AR readiness summary\n"
            "  02_Pre_Submission_Checklist.csv     — What changed, exact evidence, whom to ask\n"
            "  03_RTA_Clarification_Draft_EN_AR.txt — Bilingual RTA clarification draft\n"
            "  04_DEWA_Clarification_Draft_EN_AR.txt — Bilingual DEWA clarification draft\n"
            + ("  05_Dubai_ZA-DC-T-120_RedCloud_Diff.png — Auto-clouded visual revision diff\n" if red_cloud_png_b64 else "")
            + "\nDISCLAIMER: Preliminary pre-submission reconciliation pack only. "
            "Plotline does NOT issue official RTA, DEWA, or Dubai Municipality approvals.\n"
        )
        zf.writestr("README_SUBMISSION_MANIFEST.txt", manifest)

    return buf.getvalue()
