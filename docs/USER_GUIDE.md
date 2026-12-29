# Plotline user guide

Double-click `Open Plotline.cmd` in the project folder for local review. Use the address printed by that window. Close the old launcher and reopen after an update.

Alternatively, from the repository root in Windows PowerShell run `.\scripts\start_plotline.ps1`. Keep the terminal open. The application opens in your browser once ready. The preferred address is http://127.0.0.1:8001. If busy, use the address printed in that terminal. Stop with Ctrl+C. Restart an older running server to load backend changes.

1. Select New project. Enter a name and optionally a location. Select Create project.
2. Choose Upload baseline. For analysis choose Vector PDF, select the page, confirm the revision code and extract geometry. Review scale and roles before saving. Alternatively use validated geometry JSON.
3. Use Import Revision to add the next drawing under a different code. Check highlighted changes and inspect properties, evidence and source documents.
4. For a scan or image, expand Drawing viewer. Save the sheet and select two sheets for visual comparison. The viewer stores rendered pages. Save your source files separately. Scans do not automatically establish engineering geometry.
5. Ask Plotline runs local engineering checks. Enter a question, run the review and inspect the evidence. Project documents remain local under normal launcher settings.
6. Add requirements and issues in their respective pages. Supporting PDF upload stores the document immediately. Review suggested text against the source PDF. Use History to search across events.
7. Reports offers Print / Save PDF, review JSON and issues CSV. Check the source pages, limitations and project revision before sharing.
8. Projects > Manage permits renaming or archiving. Restore through Archive. Delete requires the project name and hides records without erasing files.

## Reviewing revisions

On a saved sheet choose Calibrate and trace. Pick two points with a known separation and enter the distance in metres. Trace the plot and each supported feature, then save. Check the draft geometry and validate before promotion. On two sheets use Register sheets. Alternate between baseline and current for three pairs of landmarks. The first two pairs determine a similarity transform. The third must agree within 1% of sheet width. This visual check cannot establish a surveyed clearance.

In Alternatives save a candidate as a draft. Promoting a draft or changing the active revision reopens resolved manual issues and flags confirmed requirements for reassessment. Review these records again even if the changed feature seems unrelated.

Ask Plotline uses local checks by default. With a separately installed and running local Ollama model, use `./scripts/start_plotline.ps1 -LocalOllama` for optional model assistance. The normal launcher keeps external inference disabled.

## NVIDIA review

Close any prior launcher and double-click Open Plotline NVIDIA.cmd. The backend reads NVIDIA_API_KEY from the environment or local .env file. Open a project with an active revision and choose Ask Plotline. Select Send this review to NVIDIA before submitting. It resets after one request. Extracted project text and review context may leave your computer. The limit is six calls. Check the displayed provider, status and inference provenance. A completed job alone does not establish successful inference.

Run Check NVIDIA.cmd before using the NVIDIA launcher. It lists the catalog and tries up to two listed chat candidates using a fixed probe. A second candidate is tried only after HTTP 404 or 410. Successful verification stores only a model identifier under backend/data/nvidia-verified.txt. Restart Open Plotline NVIDIA.cmd to use it. Verification tests basic JSON generation only.

## Groq and Gemini

Check Groq.cmd runs one short prompt using GROQ_API_KEY from the backend environment or .env. The check sends no project data. A successful probe verifies one JSON response. A complete investigation requires separate verification.

Open Plotline AI.cmd enables Groq and Gemini alongside local checks. In Ask Plotline select a provider for one review. Missing credentials disable that option. Choosing a cloud provider shares review context including potentially extracted text. A local review sends nothing. Use the technical details to inspect the provider and evidence.

## Drawing checks

Test Drawings/Setting-out-2814016.jpg is a rendered page from a published villa setting-out drawing. Use Drawing viewer, save the sheet and verify scale before tracing. Source https://transfastgroup.net/wp-content/uploads/2021/07/setting_out_plan_as_revised1608623701418-2.pdf

The R01 and R02 PDFs are generated regression fixtures unrelated to that project. Do not pair the villa sheet with either one. PDF Differences can ignore native text rectangles. Switch that filter off to check dimensions or linework under text. Strongly correlated translations may be compensated when doing so reduces residual pixel error. Check the originals before interpreting changes.

## End-to-end Groq verification

Check Groq Review.cmd imports two generated vector plans into a temporary database, checks the undeclared 10 m displacement and requests an investigation through the same job endpoint as Ask Plotline. It permits up to four calls and never reads the user's project drawings. A verified result requires a saved run, live Groq inference, at least one validated model-selected tool and an accepted model summary. Check decisions_after_observation separately for evidence of a follow-up decision.
