"""Isolated browser smoke test for the project library and print report."""
import os
import subprocess
import tempfile
from pathlib import Path
import pymupdf
from playwright.sync_api import sync_playwright
from browser_e2e import ROOT, _find_free_port, _wait_ready


def main():
    with tempfile.TemporaryDirectory() as tmp:
        port = _find_free_port()
        url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, PLOTLINE_DATA=tmp, PLOTLINE_WEB_ORIGIN=url,
                   PLOTLINE_IGNORE_DOTENV="1", PLOTLINE_ENABLE_MODEL_ASSIST="0",
                   PLOTLINE_AI_PROVIDER="deterministic_fallback")
        with (Path(tmp) / "server.log").open("w", encoding="utf-8") as log:
            server = subprocess.Popen([str(ROOT / ".venv/Scripts/python.exe"), "-m", "uvicorn",
                                       "backend.app:app", "--host", "127.0.0.1", "--port", str(port)],
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                _wait_ready(url, server, 60)
                with sync_playwright() as p:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                    page = browser.new_page(viewport={"width": 1366, "height": 768})
                    page.goto(url)
                    page.wait_for_selector(".project-preview svg[aria-label='Interactive site geometry drawing']")
                    page.get_by_role("button", name="Open Al Safa Residences").click()
                    page.get_by_role("button", name="Focus drawing").click()
                    assert page.get_by_role("button", name="Show inspector").is_visible()
                    page.get_by_role("button", name="Show inspector").click()
                    shots = ROOT / "docs/audit_screenshots/after_revamp"
                    shots.mkdir(parents=True, exist_ok=True)
                    for w,h in ((1280,720),(1024,768),(768,900)):
                        page.set_viewport_size({"width":w,"height":h})
                        page.wait_for_timeout(150)
                        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 4, f"Horizontal overflow at {w}x{h}"
                        page.screenshot(path=str(shots / f"workspace_{w}x{h}.png"))
                    page.set_viewport_size({"width":1366,"height":768})
                    page.get_by_role("button", name="Review Report").click()
                    page.wait_for_selector(".review-report h1")
                    page.screenshot(path=str(shots / "12_report_preview.png"))
                    report = page.pdf(format="A4", print_background=True, margin={"top":"12mm","bottom":"12mm","left":"12mm","right":"12mm"})
                    with pymupdf.open(stream=report, filetype="pdf") as doc:
                        contents = "\n".join(p.get_text() for p in doc)
                        assert "Al Safa Residences" in contents
                        assert "Review limitations" in contents
                        assert "NOT AN OFFICIAL APPROVAL" in contents
                        assert "Print / Save PDF" not in contents
                        for index, pdf_page in enumerate(doc, start=1):
                            pdf_page.get_pixmap(matrix=pymupdf.Matrix(1.3,1.3)).save(str(shots / f"report_page_{index}.png"))
                        print(f"Report verified: {len(doc)} A4 pages, expected report text and fictional disclosure, no print controls.")
                    browser.close()
            finally:
                server.terminate()
                server.wait(timeout=15)


if __name__ == "__main__":
    main()
