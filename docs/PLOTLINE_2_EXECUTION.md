# Plotline 2 execution

## Follow-up implementation

The table below is the original audit. These changes supersede its earlier status.

- M27 to M29. Reproduced the shared error screen by opening Impact before a baseline. The empty response now includes index fields, Impact checks for geometry and route changes reset the error boundary.
- M30 to M34. Calibrated manual tracing, persisted visual registration, linked PDF navigation, selected-page diff, direct project-to-upload path and keyboard-adjustable inspector. Scanned semantic extraction remains manual.
- M35 to M37. Supporting text candidates, issue links, comments, draft-first alternatives, reassessment on switching active revisions and paged activity search. Reassessment applies conservatively across the project.
- M38 and M39. Local model dispatch is optional, limited to six calls per job. The standard launcher uses local checks. No verified live model generation.
- M40 to M43. Selected page report images, unsaved form safeguards, expanded browser tests and fresh benchmark. See verification for scope. Native zoom, arbitrary large documents and full keyboard coverage remain unverified.

## Initial working tree

 M .env.example
 M README.md
 M backend/agent.py
 M backend/ai_provider.py
 M backend/change_detector.py
 M backend/v2_router.py
 M docs/ARCHITECTURE.md
 M docs/IMPLEMENTATION_STATUS.md
 M frontend/src/components/SiteCanvas.tsx
 M frontend/src/main.tsx
 M frontend/src/style.css
 M frontend/src/types.ts
 M frontend/src/views/ApprovalDnaView.tsx
 M frontend/src/views/CommunityImpactView.tsx
 M frontend/src/views/DesignAlternativesView.tsx
 M frontend/src/views/DesignWorkspaceView.tsx
 M frontend/src/views/OverviewView.tsx
 M scripts/provider_live_smoke.py
 M tests/browser_e2e.py
?? backend/investigation_jobs.py
?? backend/pdf_vector_extractor.py
?? docs/BASELINE_AUDIT.md
?? docs/DEMO_SCRIPT.md
?? docs/FINAL_VERIFICATION_REPORT.md
?? docs/NVIDIA_VALIDATION_REPORT.md
?? docs/PROTOTYPE_EXECUTION_STATUS.md
?? docs/SUPPORTED_INPUTS.md
?? docs/USER_GUIDE.md
?? docs/plotbench_results/
?? frontend/src/features/
?? frontend/src/workspace.css
?? scripts/serve_plotline.py
?? scripts/start_plotline.ps1
?? tests/browser_launcher_smoke.py
?? tests/browser_report_smoke.py
?? tests/test_investigation_jobs.py
?? tests/test_m13c_m14_workflow.py
?? tests/test_m14_1_pdf_reliability.py
?? tests/test_nvidia_provider.py
?? tests/test_pdf_vector_ingestion.py

## Milestone results

| Work | Current result | Remaining |
|---|---|---|
| M27 | Inspected seed paths, UI, APIs and custom browser workflow | Exhaustive button matrix and pre-change live reproduction incomplete |
| M28 | Normal startup and library exclude seeded projects. Test fixture switch is isolated. SQLite backed up before changes. | Historical records retained. Developer utilities still exist. |
| M29 | Project create, edit, list, search, archive, restore, confirmed soft deletion, error reporting and URL state | Full cancellation and stale-cache coverage outstanding |
| M30 | Vector PDF import, page selection, scale and role overrides, geometry JSON and visual raster sheets | Freehand geometry correction and scanned semantic extraction incomplete |
| M31 | Geometry differences, PDF overlay, visual offsets and opacity | No saved control-point registration or alignment quality gate |
| M32 | New hash navigation, persistent rail, layout, larger type and split entry point | Uses React state and browser navigation. No extra router/query package or bundled fonts. Existing styles still used. |
| M33 | Empty library, search and sorting, project dialog, overview, lazy previews | Multi-step creation wizard incomplete |
| M34 | Drawing controls and tabbed inspector | No fully synchronized independent viewers or tested resize handle |
| M35 | Manual requirements with evidence, condition links and existing impact checks | No automatic condition extraction or complete bidirectional synchronization |
| M36 | Existing simulation and comparison retained, confirmation before applying | Independent draft conversion still needed |
| M37 | Manual issue register, supporting files and searchable recent history | Automatic reopening of manual records, threaded comments and full history links incomplete |
| M38 | NVIDIA default changed to nvidia/nemotron-3-super-120b-a12b. Single synthetic probe returned network_error | No external generation or adaptive proof. Existing environment overrides still take precedence. |
| M39 | Local Ask Plotline in Drawings with actual job progress | No global assistant or live model job integration |
| M40 | PDF print, CSV and JSON exports. Source illustrations show page one. | Multi-page selection in printed drawings remains limited |
| M41 | Launcher, error display, larger controls and responsive layouts | Keyboard audit, unsaved edit warnings and large-file performance work remain |
| M42 | Clean database, restart, selected engine and browser tests | Full regression and fresh benchmark totals unverified |
| M43 | Six widths, reflow samples, print inspection and local instructions | Native zoom and exhaustive visual inspection incomplete |

## Files in this pass, relative to repository root

- Backend changes in backend/app.py, backend/v2_router.py, backend/community_impact.py and backend/ai_provider.py. Updated .env.example.
- New frontend/src/Project.tsx, frontend/src/Records.tsx and frontend/src/product.css. Updated frontend/src/main.tsx, style.css, workspace.css, components/SiteCanvas.tsx, components/PdfEvidenceModal.tsx, features/ProjectLibrary.tsx and features/ReviewReport.tsx. Updated views/OverviewView.tsx, DesignWorkspaceView.tsx, ApprovalDnaView.tsx, CommunityImpactView.tsx, CoordinationCentreView.tsx, ProjectMemoryView.tsx, DesignAlternativesView.tsx and BenchmarkView.tsx under frontend/src.
- Updated scripts/start_plotline.ps1 and added scripts/test_engine.py.
- Added tests/test_clean_project.py. Updated tests/browser_launcher_smoke.py, tests/test_nvidia_provider.py and tests/test_investigation_jobs.py.
- Updated README.md, docs/ARCHITECTURE.md, docs/SUPPORTED_INPUTS.md and docs/USER_GUIDE.md. Added docs/PLOTLINE_2_EXECUTION.md, docs/PLOTLINE_2_VERIFICATION.md and docs/PLOTLINE_2_FUNCTIONAL_AUDIT.md.
- Generated local evidence under docs/audit_screenshots/plotline_2. SQLite backup under backend/data/pre-plotline2-72ab72289ace4752ad2697df764e1615.sqlite3.
