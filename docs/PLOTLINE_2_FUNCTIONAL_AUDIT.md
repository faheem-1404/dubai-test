# Functional audit

Startup seeded both schemas and refreshed fixtures on page load. Project previews requested every workspace. Eight data requests swallowed failures. Custom PDF selection required A-101. Empty projects exposed comparison actions. See verification for test coverage.
| Feature | Expected | Defect | Repair | Evidence |
|---|---|---|---|---|
| Project start | Empty library | Repeated dual seeding | Opt-in test fixtures only | Clean API and Chrome |
| Project loading | Visible failures | Silent catch handlers | Named section errors and retry | Source inspection |
| Preview | Lightweight loading | All workspaces fetched | Summary and lazy document image | Chrome |
| Drawing | Project-specific documents | Hardcoded A-101 | Filter by project and revision | Two custom PDFs |
| Job execution | Correct project in worker | Worker lost fixture context | Validate connection database | Job regression |
| Archiving | Restore same project | No lifecycle controls | Project visibility table | Chrome archive and restore |
| Evidence | Project isolation | File routes missed visibility checks | Verify parent project | Restart and deletion test |
| Reports | Clear provenance | Raw job steps and internal events printed | Summarized investigation and engineer event types | Print inspection |
