# Plotline

Plotline is a local web application for reviewing engineering drawing revisions. It compares sheets, records evidence, and helps engineers track design decisions. The React interface and FastAPI backend run together on your computer. A fresh installation starts with an empty project library.

## Install on Windows

Install Git, Python 3.13, and Node.js 20.19 or 22 with npm. This workflow was tested with Python 3.13.5 and Node.js 20.19.6. Internet access is required to install dependencies. No API key or separate database server is required for local checks.

If you already have this repository, open PowerShell in the folder containing `package.json` and skip the clone step. For a new checkout of the PR branch, run

```powershell
git clone --branch feat/plotline-v2-engineering-intelligence https://github.com/boss477/dubai-hackahrton.git
Set-Location ".\dubai-hackahrton"
```

Run these commands from the repository root. Wait for each step to finish successfully.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build
```

If the Python launcher is unavailable, use `python -m venv .venv` with Python 3.13 on PATH. You do not need to activate the virtual environment. Keep the existing `.venv` when updating a working installation.

## Open the website

Double-click **Open Plotline.cmd** in the project folder or run

```powershell
& ".\Open Plotline.cmd"
```

The launcher rebuilds stale frontend assets and opens the browser after the server is ready. The preferred address is [http://127.0.0.1:8010](http://127.0.0.1:8010). **Always use the URL printed after "Plotline is ready"**. If another service uses 8010, Plotline selects a free port automatically. Append `/docs` to that URL for the API documentation. Keep the terminal open. Press Ctrl+C to stop it. Restart after backend updates.

For a different port or a terminal without the Windows launcher, after building, run

```powershell
.\.venv\Scripts\python.exe scripts\serve_plotline.py --port 8020 --open-browser
```

## First review

1. Select **New project**, enter a name and choose **Create and add drawing**.
2. For a structured comparison use **Test Drawings/R01-Baseline.pdf** as the baseline. Choose page 1, extract the geometry, review the detected objects and scale, then confirm the baseline as R01.
3. Import **Test Drawings/R02-Revision.pdf** as **R02**. Use the revision note "Minor internal bedroom modification." Check the geometry and save. Each revision code is immutable.
4. Compare R01 with R02. The generated test moves the main driveway 10 m. Check the old and new positions against the PDF before interpreting the impact.
5. In **Ask Plotline**, select **Local checks** or configure Groq below. Try "What changed between R01 and R02? Which changes are missing from the revision note? What evidence is missing for pedestrian access and buried utilities?"
6. Review the cited evidence. Track unresolved work in **Issues**, inspect **History** and export the review from **Reports**.

## Compare architectural sheets

Use **Drawings > Drawing viewer** for a PDF, PNG or JPEG. Save the baseline and revised pages separately with **Save sheet**. Select the pair and choose **Analyse changes**. This workflow can be used before importing calibrated engineering geometry.

- Automatic alignment estimates rotation, scale and translation. If matching fails, open **Register sheets**, alternate between the same three widely spaced landmarks on each sheet and check the residual. Verify alignment across the whole drawing.
- Red marks removals and green marks additions. Choose a region to highlight it. Include smaller changes to inspect less prominent differences. Review up to 500 candidate regions in descending order of changed pixels.
- Native PDF text and identifiable annotation layers can be masked. Select a right or bottom exclusion percentage for the title block and run the analysis again. Reimport older saved pages to collect PDF metadata. Scans and flattened notes can produce false positives. Pixel differences do not establish dimensions or compliance.
- To link evidence, attach the applicable PDF under **Requirements**, enter the page and an exact 12 to 2,000 character excerpt in **Evidence**, then confirm the requirement. Analyse the pair again, select a region and choose the source. Plotline checks the excerpt against that PDF page. Review the suggested action before saving an issue. The optional Dubai code section 6.4 reference applies only when the reviewer determines it is relevant.
- For public examples see [drawing sources and expected checks](Test%20Drawings/SOURCES.md). Public images are local test material. Run `.\.venv\Scripts\python.exe scripts\prepare_public_sheets.py` to recreate the Ottawa and Richmond crops from municipal PDFs. **Check Public Plans.cmd** separately attempts to download and match Milton filings. These optional downloads require network access and never upload your drawings.

## Optional Groq setup

Local analysis works without external inference. For Groq, create a local configuration once.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad.exe .env
```

Set `GROQ_API_KEY` to your own key and `PLOTLINE_GROQ_MODEL` to `openai/gpt-oss-120b`. Save the file. Never commit credentials. Close any previous server and launch **Open Plotline AI.cmd**. Select **Groq** under **Ask Plotline**. Only opt in for material you are authorized to share. A model review can transmit the question, extracted project text and review evidence.

**Check Groq.cmd** makes a live provider probe. **Check Groq Review.cmd** uses generated drawings and up to four live requests. Check for `verified: true`, model-selected tools, follow-up decisions and an accepted summary. A successful connection alone does not verify a complete investigation. Other provider launchers are optional and depend on model availability.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Python executable missing | Run `Get-Location` and `Test-Path .\.venv\Scripts\python.exe` in the repository root. Complete the installation there. |
| Browser cannot connect | Keep the launcher running, wait for readiness and copy the printed URL. Opening the built HTML file directly bypasses the API. |
| Old interface or failed requests | Stop the old server, run `npm.cmd run build`, reopen the launcher and hard refresh with Ctrl+F5. |
| Revision already exists | Keep the baseline and choose a new unused revision code. |
| No extracted geometry | Use the drawing viewer or calibrate and trace known features. Do not infer site distances from an unscaled scan. |
| Provider fails | Use local checks. Verify the selected provider, model and key with the corresponding probe. A 404 or 410 needs an endpoint or model availability check. |

Projects, uploaded documents and review history are stored locally under `backend/data/` by default. Stop the server before backing up this directory. Keep it out of version control. This launcher binds to loopback and is intended for local use.

## Verification & Testing

```powershell
# Complete backend test suite (isolated temp databases, offline provider isolation)
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe scripts/test_engine.py

# PlotBench evaluation suite (offline, isolated)
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe -m backend.plotbench

# Browser checks require Google Chrome and the Python Playwright package
.\.venv\Scripts\python.exe -m pip install playwright
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe tests\browser_launcher_smoke.py

# Safe Gemini smoke script (refuses network calls without --authorize-live)
.\.venv\Scripts\python.exe scripts\gemini_live_smoke.py
```

PlotBench writes fresh outputs to `docs/plotbench_results/` (`results.json`, `summary.csv`, `report.md`, `per_case_logs.json`). PlotBench runs cleanly from a fresh checkout with no prior artefacts.

## Disclaimers & Known Limitations

- All demonstration drawings, NOC notes, and authority replies are synthetic and marked **`FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL.`**
- Plotline never declares a government approval legally invalid or issues an official approval.
- Synthetic thresholds (e.g., `2.0 m` accessible clear width) are configurable demonstration values, not official Dubai regulatory requirements.
- 2D utility corridor intersections explicitly note when subsurface invert depth/clearance surveys are missing.
- General-purpose multimodal LLM benchmark metrics remain intentionally `null` when no live external inference is executed.
- All outputs are preliminary engineering analyses subject to qualified professional review.
