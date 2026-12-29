import unittest
from io import BytesIO

import pymupdf
from PIL import Image, ImageChops

from backend.analysis_tools import extract
from backend.evaluate import score
import test_workflow


class AnalysisTests(unittest.TestCase):
    def test_english_scan(self):
        with pymupdf.open() as source, pymupdf.open() as scan:
            sheet = source.new_page(width=450, height=150)
            sheet.insert_text((24, 60), "Drawing A-101 revision B", fontsize=24)
            image = sheet.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
            page = scan.new_page(width=450, height=150)
            page.insert_image(page.rect, stream=image)
            text, method = extract(page)
            self.assertEqual(method, "ocr")
            self.assertIn("revision B", text)

    def test_pilot_scores_missed_and_incorrectly_closed(self):
        report = score({"id":"pilot","findings":[{"key":"road","status":"resolved"}]},
                       {"project_id":"pilot","minutes":4,"issues":[
                           {"key":"road","important":True,"expected_status":"open"},
                           {"key":"utility","important":True,"expected_status":"open"}]})
        self.assertEqual(report["important_issues_missed"], ["utility"])
        self.assertEqual(report["issues_incorrectly_cleared"], ["road"])


class RevisionTests(unittest.TestCase):
    setUp = test_workflow.WorkflowTests.setUp
    tearDown = test_workflow.WorkflowTests.tearDown

    def test_difference_and_revision_history(self):
        base = f"/api/projects/{self.project}"
        overlay = self.client.get(base + "/difference/1")
        self.assertEqual(overlay.status_code, 200)
        with Image.open(BytesIO(overlay.content)) as img:
            self.assertTrue(any(color == (206,70,39) for _, color in img.getcolors(img.width * img.height)))
        self.assertEqual(self.client.get(base + "/difference/2").status_code, 422)
        new = self.client.post(base + "/next-revision").json()["id"]
        pack = self.client.get(f"/api/projects/{new}").json()
        self.assertEqual(sorted(d["role"] for d in pack["documents"]), ["baseline","road","utility"])
        self.assertEqual(pack["findings"], [])
        self.assertEqual(len(self.client.get(base).json()["findings"]), 2)
