import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient
from backend.app import create_app


class CleanProjectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.enterContext(patch.dict(os.environ, {"PLOTLINE_TEST_FIXTURES":"0", "PLOTLINE_IGNORE_DOTENV":"1", "PLOTLINE_ENABLE_MODEL_ASSIST":"0"}))

    def test_projects_and_evidence_survive_restart(self):
        root = "/api/v2/projects"
        with TestClient(create_app(self.directory)) as c:
            self.assertEqual(c.get(root).json(), [])
            self.assertEqual(c.get("/api/projects").json(), [])
            self.assertEqual(c.post("/api/v2/demo/ensure").status_code,404)
            a,b = [root+"/"+c.post(root+"/custom",json={"name":name}).json()["id"] for name in ("North","South")]
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50,70),"Maintain access")
                pdf = doc.tobytes()
            response=c.post(a+"/supporting-file",files={"file":("plan.pdf",pdf,"application/pdf")})
            self.assertEqual(response.status_code,201,response.text)
            attachment=response.json()["id"]
            body={"title":"Access","attachment":attachment,"status":"Confirmed"}
            self.assertEqual(c.post(b+"/records/requirement",json=body).status_code,404)
            self.assertEqual(c.post(a+"/records/requirement",json={**body,"page":"9"}).status_code,422)
            saved=c.post(a+"/records/requirement",json=body)
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(c.post(a+"/records/issue",json={"title":"Access","status":"Resolved"}).status_code,422)
            self.assertEqual(c.post(a+"/render-sheet",files={"file":("bad.pdf",b"bad")}).status_code,422)
            self.assertEqual(c.patch(a+"/details",json={"name":"North","state":"deleted","confirmation":"wrong"}).status_code,409)
        with TestClient(create_app(self.directory)) as c:
            self.assertEqual(len(c.get(root).json()),2)
            self.assertEqual(c.get(b+"/records?kind=requirement").json(),[])
            self.assertEqual(c.get(a+"/records?kind=requirement").json()[0]["payload"]["attachment"],attachment)
            self.assertEqual(c.get("/api/v2/documents/"+attachment+"/file").content,pdf)
            self.assertEqual(c.patch(a+"/details",json={"name":"North","state":"deleted","confirmation":"North"}).status_code,200)
            self.assertEqual(c.get(a).status_code,404)
            self.assertEqual(c.get("/api/v2/documents/"+attachment+"/file").status_code,404)
            self.assertEqual(len(c.get(root).json()),1)

    def test_traced_boundary_can_establish_first_baseline(self):
        with TestClient(create_app(self.directory)) as client:
            root = "/api/v2/projects"
            url = root + "/" + client.post(root+"/custom",json={"name":"Trace review"}).json()["id"]
            geometry = {
                "units":"metres","coordinate_reference":"LOCAL_PLOT_METRES",
                "plot_boundary":{"type":"Polygon","coordinates":[[[0,0],[30,0],[30,20],[0,20],[0,0]]]},
            }
            result = client.post(url+"/upload-revision",json={
                "site_geometry":geometry,"save_as_draft":True,"revision_code":"TR-01",
                "stated_description":"Manually traced from plan",
            })
            self.assertEqual(result.status_code,201,result.text[:400])
            self.assertTrue(result.json()["validation"]["valid"])
            self.assertIsNone(client.get(url).json()["active_revision"])
            response=client.post(url+"/revisions/TR-01/promote",json={"confirmed":True})
            self.assertTrue(response.is_success,response.text[:400])
            active=client.get(url).json()["active_revision"]
            self.assertTrue(active["is_baseline"])
            self.assertEqual(active["site_geometry"]["plot_boundary"],geometry["plot_boundary"])
