"""Verify the foreground launcher survives a busy preferred port and serves the UI."""
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    sys.stdout.reconfigure(errors="replace")
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        preferred = occupied.getsockname()[1]
        with (Path(tmp) / "server.log").open("w+", encoding="utf-8") as log:
            env = dict(os.environ, PLOTLINE_DATA=tmp, PLOTLINE_IGNORE_DOTENV="1",
                       PLOTLINE_ENABLE_MODEL_ASSIST="1", PLOTLINE_ALLOWED_PROVIDERS="groq,gemini,deterministic_fallback",GROQ_API_KEY="fixture-only",GEMINI_API_KEY="",
                       PLOTLINE_AI_PROVIDER="deterministic_fallback")
            server = subprocess.Popen(
                [sys.executable, "-u", "scripts/serve_plotline.py", "--ensure-build", "--port", str(preferred)],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 65
                while time.monotonic() < deadline:
                    log.seek(0)
                    output = log.read()
                    match = re.search(r"Plotline is ready: (http://127\.0\.0\.1:(\d+))", output)
                    if match:
                        break
                    if server.poll() is not None:
                        raise RuntimeError(output)
                    time.sleep(0.3)
                else:
                    raise RuntimeError(f"Readiness timed out: {output}")
                url = match.group(1)
                assert int(match.group(2)) != preferred
                with sync_playwright() as p:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    sys.path.insert(0,str(ROOT))
                    from tests.test_pdf_vector_ingestion import make_independent_site_pdf
                    shots=ROOT/'docs/audit_screenshots/plotline_2'
                    shots.mkdir(exist_ok=True,parents=True)
                    page.set_default_timeout(25000)
                    page.on("response",lambda r: print(r.status,r.url,flush=True) if r.status>=400 else None)
                    page.goto(url)
                    def click(label):
                        page.get_by_role('button',name=label,exact=True).first.click()
                    def shot(name):
                        page.screenshot(path=str(shots/(name+'.png')))
                    try:
                        page.get_by_text("Create your first project").wait_for()
                        shot('empty')
                        click('New project')
                        page.get_by_label("Project name").fill("Harbour Court")
                        click("Create project")
                        page.get_by_role('heading',name='Harbour Court').wait_for()
                        shot('overview')
                        for key in ("impact","alternatives","coordination","memory","report","settings","dna","workspace","overview"):
                            page.locator(f'nav a[href$="/{key}"]').click()
                            page.wait_for_timeout(200)
                            assert not page.get_by_text("Unable to display this view").count(),key
                        click("Upload baseline")
                        page.locator("summary",has_text="Drawing viewer").first.click()
                        import pymupdf
                        preview=Path(tmp)/"drawing.png"
                        with pymupdf.open() as document:
                            sheet=document.new_page()
                            sheet.draw_rect((25,25,200,200))
                            sheet.get_pixmap().save(preview)
                        page.get_by_label("Drawing file").set_input_files(str(preview))
                        click("Save sheet")
                        page.locator("img[alt='Current sheet']").wait_for()
                        page.locator("summary",has_text="Drawing viewer").first.click()
                        page.locator('summary',has_text='Drawing viewer').first.click()
                        page.locator('summary',has_text='Calibrate and trace').click()
                        picture=page.get_by_alt_text('Sheet for tracing')
                        for px,py in [(40,50),(140,50)]:
                            picture.click(position={"x":px,"y":py})
                        page.get_by_label("Known distance (m)").fill("10")
                        page.get_by_label("Trace feature").select_option('plot_boundary')
                        for px,py in [(40,250),(340,250),(340,50),(40,50)]:
                            picture.click(position={"x":px,"y":py})
                        click("Save trace")
                        page.get_by_text('Trace saved',exact=True).wait_for()
                        click("Save sheet")
                        page.locator('summary',has_text='Register sheets').click()
                        for px,py in [(25,30),(110,30),(110,140)]:
                            for label in ('Baseline landmarks','Current landmarks'):
                                page.get_by_alt_text(label).click(position={"x":px,"y":py})
                        page.once('dialog',lambda dialog: dialog.accept())
                        click("Check alignment")
                        page.locator('summary',has_text='saved alignment').wait_for(state='attached')
                        page.reload()
                        page.locator('summary',has_text='saved alignment').wait_for(state='attached')
                        click("Analyse changes")
                        page.get_by_text("Landmarks alignment", exact=False).first.wait_for()
                        page.locator("details.sheet[open] > summary").click()
                        for i in (1,2):
                            path=Path(tmp)/f"sheet{i}.pdf"
                            path.write_bytes(make_independent_site_pdf(driveway_cx_m=12 if i==1 else 22,driveway_w_m=6,revision_note="Baseline plan." if i==1 else "Minor internal bedroom modification."))
                            if i==2:
                                with pymupdf.open(stream=path.read_bytes(),filetype="pdf") as pdf:
                                    pdf.new_page(pno=0).insert_text((70,80),"Cover page only")
                                    path.write_bytes(pdf.tobytes())
                            if i==2 and page.get_by_text("Import Revision",exact=True).count():click("Import Revision")
                            field=page.locator("input[placeholder*='R01']")
                            assert field.input_value()==f"R0{i}",field.input_value()
                            if i==2:
                                field.fill("R01")
                                page.get_by_text("Revision already saved.",exact=False).first.wait_for()
                                click("Use R02")
                            page.set_input_files("input[aria-label='Upload vector PDF']",str(path))
                            if i==2:
                                page.get_by_label("PDF page",exact=True).fill("2")
                            click("Extract Vector Geometry")
                            click("Confirm & Save Revision")
                            page.wait_for_selector(f"text=Committed vector PDF revision R0{i}")
                            page.wait_for_selector("select[aria-label='Select revision'] option[value='R0%d']"%i,state='attached')
                        page.wait_for_selector(".pl-badge.purple:has-text('UNDECLARED')")
                        if page.get_by_text("Hide Import",exact=True).count():click("Hide Import")
                        for width,height in [(1280,720),(1366,768),(1440,900),(1536,864),(1920,1080),(2560,1440)]:
                            page.set_viewport_size(dict(width=width,height=height))
                            page.evaluate("window.scrollTo(0,0)")
                            shot(str(width))
                            assert page.evaluate("document.documentElement.scrollWidth")<=width
                            print(width,"verified",flush=True)
                        slider=page.get_by_label("Inspector width")
                        panel=page.locator(".workspace-inspector")
                        before=panel.bounding_box()["width"]
                        slider.press("End")
                        page.wait_for_function("w=>document.querySelector('.workspace-inspector').offsetWidth>w+15",arg=before)
                        slider.press("Home")
                        for ratio in (1.25,1.5):
                            page.set_viewport_size(dict(width=round(1440/ratio),height=round(900/ratio)))
                            shot("reflow-"+str(ratio))
                        page.set_viewport_size(dict(width=1440,height=900))
                        click("Side by side")
                        page.get_by_alt_text("Active PDF",exact=True).wait_for()
                        assert "/pages/2" in page.get_by_alt_text("Active PDF",exact=True).get_attribute("src")
                        assert "/pages/1" in page.get_by_alt_text("Baseline PDF",exact=True).get_attribute("src")
                        page.get_by_label("Linked zoom").press("End")
                        page.wait_for_function("""() => [...document.querySelectorAll('img[alt$=" PDF"]')].every(i=>i.naturalWidth>0)""")
                        page.get_by_alt_text("Active PDF",exact=True).evaluate("img=>img.parentElement.scrollLeft=140")
                        page.wait_for_function("""() => document.querySelector('img[alt="Baseline PDF"]').parentElement.scrollLeft>10""")
                        with page.expect_response(lambda response: "/changes/overlay?" in response.url and "revised_page=2" in response.url) as diff:
                            click("Differences")
                        assert diff.value.ok
                        page.get_by_alt_text("PDF change overlay").wait_for()
                        click("Geometry")
                        click("Ask Plotline")
                        choice=page.get_by_label("Run this review with")
                        choice.select_option("groq")
                        page.get_by_text("Applies once.",exact=False).first.wait_for()
                        choice.select_option("")
                        click("Run review")
                        page.get_by_text("Review findings",exact=True).first.wait_for(timeout=30000)
                        findings=page.locator(".review-result")
                        assert "confirmed_geometric_inconsistency" not in findings.inner_text()
                        assert "10.0 m" in findings.inner_text()
                        for label in ["Issues","Requirements","Impact analysis","Alternatives","History","Reports","Settings"]:
                            page.locator("nav a",has_text=label).first.click()
                            page.wait_for_timeout(300)
                            if label in ("Issues","Requirements"):
                                kind="issue" if label=="Issues" else "requirement"
                                click("Add "+kind)
                                page.locator(".register input[type=file]").set_input_files(str(path))
                                page.get_by_text("View sheet2.pdf").first.wait_for()
                                page.locator(".register .fields input").first.fill("Review access")
                                click("Save "+kind)
                                page.get_by_text("Review access",exact=True).first.wait_for()
                            if label=="History":
                                search=page.get_by_label("Search activity",exact=True)
                                search.fill("zzzznoactivity")
                                page.get_by_text("No matching activity.").wait_for()
                                search.fill("")
                                page.locator("article").first.wait_for()
                            shot(label)
                            if label=="Reports":
                                for button in ["Export issues CSV","Export review JSON"]:
                                    with page.expect_download() as dl:click(button)
                                    assert dl.value.path().stat().st_size>20
                                page.pdf(path=str(shots/"report.pdf"),format="A4",print_background=True)
                        page.reload()
                        page.get_by_text("Analysis settings").wait_for()
                        page.locator("nav a",has_text="Projects").first.click()
                        click("Manage")
                        click("Archive")
                        page.get_by_text("Create your first project").wait_for()
                        page.locator("nav a",has_text="Archive").click()
                        click("Manage")
                        click("Restore")
                        page.get_by_text("No archived projects").wait_for()
                        page.locator("nav a",has_text="Projects").first.click()
                        page.get_by_role("link",name="Open",exact=True).click()
                        page.get_by_role("heading",name="Harbour Court").wait_for()
                        page.locator("nav a",has_text="Projects").first.click()
                        click("New project")
                        page.get_by_label("Project name").fill("Second site")
                        click("Create and add drawing")
                        page.get_by_text("Baseline drawing",exact=True).first.wait_for()
                        source=ROOT/"Test Drawings"/"Setting-out-2814016.jpg"
                        if source.exists():
                            page.locator("summary",has_text="Drawing viewer").first.click()
                            page.get_by_label("Drawing file").set_input_files(str(source))
                            click("Save sheet")
                            page.locator("img[alt='Current sheet']").wait_for()
                            page.reload()
                            page.locator("img[alt='Current sheet']").wait_for()
                            page.wait_for_function("""() => document.querySelector('img[alt="Current sheet"]').naturalWidth>500""")
                            print("Dubai setting-out sheet reopened",flush=True)
                        if (ROOT/'Test Drawings'/'Ottawa-Original.png').exists():
                            if not page.locator('details.sheet[open]').count():
                                page.locator("summary",has_text="Drawing viewer").first.click()
                            for version in ('Original','Revised'):
                                name='Ottawa-'+version+'.png'
                                page.get_by_label("Drawing file").set_input_files(str(ROOT/'Test Drawings'/name))
                                click("Save sheet")
                                page.wait_for_function("""name=>document.querySelector('select[aria-label="Current"]')?.selectedOptions[0]?.textContent.includes(name)""",arg=name)
                            page.locator('select[aria-label="Baseline"]').select_option(value=page.locator('select[aria-label="Baseline"] option',has_text='Ottawa-Original').get_attribute('value'))
                            click('Analyse changes')
                            page.get_by_text('Automatic alignment',exact=False).first.wait_for()
                            page.get_by_label("Change region").wait_for()
                            page.get_by_label("Review against a source").select_option('dubai')
                            page.get_by_text("Parking or garage doors",exact=False).first.wait_for()
                            print("Ottawa pair aligned and reference preview verified",flush=True)
                        assert not errors,errors
                    except Exception:
                        print(errors,page.locator('body').inner_text()[:1400],flush=True)
                        shot('failure')
                        raise
                    browser.close()
                print(f"PASS: occupied port {preferred}, selected {url}, HTML/API/library/workspace loaded.")
            finally:
                server.terminate()
                server.wait(timeout=15)


if __name__ == "__main__":
    main()
