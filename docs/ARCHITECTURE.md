# Plotline — System Architecture

## Overview

### Plotline 2 runtime

The launcher serves the compiled React application and FastAPI from one loopback origin. The React entry point handles URL hash navigation. Project.tsx coordinates project data, job polling and revisions. Records.tsx contains manual review records, visual sheet comparison and exports. ProjectLibrary.tsx loads summaries and lazy previews.

Startup adds project_visibility and project_records to SQLite. Existing sample records are excluded from the normal project list. The fixture runner explicitly opts into isolated engineering test data. Soft deletion retains source files and database records. The file and preview handlers check project visibility. These local controls do not provide multi-user authentication.

Sheet previews are separate from vector extraction. Requirements entered through the register create a manual condition. A confirmed requirement is an engineer's statement and does not verify geometry. Local review jobs retain actual tool events. External model inference remains unverified.

### Earlier implementation notes


## Information Governance

1. **Explicitly documented conditions** (`explicit_condition`) — quoted from source documents with page provenance.
2. **Observed engineering properties** (`observed_property`) — deterministically computed from structured geometry or extracted PDF text/OCR.
3. **AI-inferred relationships** (`ai_inferred`) — flagged as requiring engineer verification; never silently promoted to authoritative requirements.

## Security & Safety Boundaries

- Project documents are treated as untrusted input (quoted data only; cannot invoke tools or override instructions).
- External communications remain drafts; no automatic authority submission.
- All authority responses require explicit engineer confirmation before marking a finding `resolved_by_engineer`.
- All simulated authority documents clearly display `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL.`
- PlotBench ground-truth labels (`plotbench_data.py`) are strictly isolated from inference modules.
