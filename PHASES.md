# Competition build phases

| Phase | Delivered | Acceptance check |
|---|---|---|
| 1. Assemble the document pack | Projects, original PDFs, roles, page viewer, persistent local storage | Open both revisions and the supporting drawings and letters. |
| 2. Read the evidence | Native text and English OCR for newly uploaded image-only pages, page-level extraction events | Inspect a scanned drawing label alongside its original. Existing uploads retain their original extraction. |
| 3. Compare revisions | Side-by-side plans, explicit reference checks, pixel difference overlay for corresponding equal-size pages | Inspect the shifted driveway and open the source page of each flagged document. The overlay assumes sheets are already aligned. |
| 4. Prepare the review | Named coordination owners, page quotations, optional local AI question drafting | Generate a question for one finding and verify its wording against the cited sheet. |
| 5. Track decisions | Reply upload, simulated roads reply, human confirmation, reopening, activity log and export | Resolve the road finding and verify the utility finding stays open after rerunning review. |
| 6. Evaluate with a consultant | Scoring command for exported reviews and independent engineer labels | Measure missed important issues, incorrect clearances and review minutes on an anonymised case. Real pilot results require a consultant-labelled pack and measured time. |

## Running locally
Follow the README for the base app. The English OCR model is bundled from the tesseract-ocr/tessdata_fast repository under the license in backend/ocr_data/LICENSE. The visual overlay uses corresponding page numbers. Sheet shifts, annotations and title blocks also appear as differences.

For question drafting, install Ollama and run `ollama pull qwen2.5:0.5b`. Start Ollama on its default local port. Set PLOTLINE_MODEL to select another installed model. Click **Draft a review question** next to a finding. Drafts are suggestions and never trigger status changes.

## Pilot scoring
Before looking at app findings, have the engineer identify each expected issue and record its document and required status. For the current detector use the issue key stale:<document_id> for a stale document. For other missed issues assign independent keys. Use the exported document register to find IDs, including documents with no finding. Record actual elapsed review time.

Save the following shape as labels.json with actual values, export the app review, and run `python -m backend.evaluate review.json labels.json`.

```json
{"project_id":"PROJECT_ID","minutes":12.5,"issues":[{"key":"stale:DOCUMENT_ID","important":true,"expected_status":"open"}]}
```

The current detector groups stale references by document. Evaluate finer-grained issues separately when a document has multiple independent conflicts. A real-project pilot, authenticated multi-user deployment and authority integration remain separate milestones.
In Documents, Start next revision opens a fresh comparison with the previous revised plan as baseline and copies its supporting documents. Upload the next plan and review again. Previous decisions stay in the earlier project.
