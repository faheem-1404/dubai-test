"""Conservative text-only rules. No inference of spatial clashes or regulatory validity."""
import re

PLAN = re.compile(r'\bDrawing\s+([A-Z]+-\d+)\s+revision\s+([A-Z0-9]+)\b', re.I)
SIDE = re.compile(r'\bDriveway\s+location\s*:\s*(left|right)\s+side\b', re.I)


def locate(document, pattern):
    for number, text in enumerate(document['pages'], 1):
        match = pattern.search(text)
        if match:
            return number, match
    return None


def compare(documents):
    baseline = next((d for d in documents if d['role'] == 'baseline'), None)
    revised = next((d for d in documents if d['role'] == 'revised'), None)
    if not baseline or not revised:
        raise ValueError('Upload both a baseline and a revised plan before running review.')
    before, after = locate(baseline, PLAN), locate(revised, PLAN)
    old_side, new_side = locate(baseline, SIDE), locate(revised, SIDE)
    change = bool(old_side and new_side and old_side[1][1].lower() != new_side[1][1].lower())
    comparable = bool(before and after and before[1][1].lower() == after[1][1].lower() and before[1][2].lower() != after[1][2].lower())
    findings = []
    for document in documents:
        if document['role'] not in ('road', 'utility', 'supporting'):
            continue
        evidence = None
        if comparable:
            stale = re.compile(r'\b' + re.escape(before[1][1]) + r'\s+revision\s+' + re.escape(before[1][2]) + r'\b', re.I)
            evidence = locate(document, stale)
        if not evidence and change:
            side = locate(document, SIDE)
            if side and side[1][1].lower() == old_side[1][1].lower():
                evidence = side
        if evidence:
            authority = {'road': 'Roads / RTA liaison', 'utility': 'Utilities / DEWA liaison'}.get(document['role'], 'Project engineer')
            findings.append({
                'key': f"stale:{document['id']}", 'document_id': document['id'],
                'page': evidence[0], 'quote': evidence[1][0],
                'title': 'Earlier plan reference needs review' if document['role'] != 'road' else 'Road drawing may show the earlier entrance',
                'owner': authority,
                'detail': 'This document matches the baseline plan. Ask the responsible engineer whether it still covers the revised design.',
                'baseline_page': before[0] if before else old_side[0],
                'revised_page': after[0] if after else new_side[0],
                'baseline_id': baseline['id'], 'revised_id': revised['id'],
            })
    warnings = []
    if not comparable:
        warnings.append('Drawing and revision identifiers could not be compared reliably. Manual review is required.')
    if not change:
        warnings.append('No explicit left/right driveway change was established in extracted text. Visual changes are not evaluated.')
    for d in documents:
        if d['role'] != 'reply' and any(not p.strip() for p in d['pages']):
            warnings.append(f"{d['name']}: one or more pages have no extractable text; OCR or visual review is required.")
    if not any(d['role'] in ('road', 'utility', 'supporting') for d in documents):
        warnings.append('No supporting documents were provided; the submission pack has not been checked.')
    return {'findings': findings, 'warnings': warnings, 'change': f"Driveway: {old_side[1][1].lower()} → {new_side[1][1].lower()}" if change else 'Manual change review required'}
