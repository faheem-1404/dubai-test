import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.synthetic_project import PROJECT_ID


class InvestigationJobTests(unittest.TestCase):
    def test_duplicate_jobs_cancel_and_restore_terminal_status(self):
        from backend.investigation_jobs import start_job, read_job, cancel_job
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            def worker(emit):
                emit({"type":"tool_started","tool":"synthetic"})
                entered.set()
                release.wait(10)
                emit({"type":"tool_completed","tool":"synthetic"})
                return {}
            job = start_job(path,"project","revision","goal",worker)
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(RuntimeError):
                    start_job(path,"project","revision","goal",worker)
                self.assertTrue(cancel_job(path,"project",job["id"])["cancel_requested"])
            finally:
                release.set()
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                state=read_job(path,"project",job["id"])
                if state["status"]=="cancelled":
                    break
                time.sleep(.1)
            self.assertEqual(state["status"],"cancelled")
            self.assertIsNone(state["result"])
            self.assertEqual([e["type"] for e in state["events"]],["investigation_started","tool_started"])

    def test_offline_job_persists_real_tool_events_and_result(self):
        with patch.dict(os.environ, {"PLOTLINE_TEST_FIXTURES":"1","PLOTLINE_IGNORE_DOTENV":"1","PLOTLINE_ENABLE_MODEL_ASSIST":"0"}), tempfile.TemporaryDirectory() as tmp:
            with TestClient(create_app(Path(tmp))) as client:
                response = client.post(f"/api/v2/projects/{PROJECT_ID}/agent/jobs", json={
                    "goal":"Check wheelchair access and emergency access",
                    "execution_mode":"offline_deterministic"})
                self.assertEqual(response.status_code, 202, response.text)
                jid = response.json()["id"]
                base = f"/api/v2/projects/{PROJECT_ID}/agent/jobs/{jid}"
                deadline = time.monotonic()+30
                while time.monotonic()<deadline:
                    job = client.get(base).json()
                    if job["status"] in ("completed","failed","cancelled","interrupted"):
                        break
                    time.sleep(.1)
                self.assertEqual(job["status"], "completed", job)
                completed = [e for e in job["events"] if e["type"] == "tool_completed"]
                self.assertGreater(len(completed),0)
                self.assertEqual([e["tool"] for e in completed], [s["tool"] for s in job["result"]["steps"]])
                self.assertEqual([e["event_id"] for e in job["events"]],list(range(1,len(job["events"])+1)))
                self.assertEqual(client.get(f"/api/v2/projects/other/agent/jobs/{jid}").status_code,404)
                self.assertEqual(client.get(base).json()["status"],"completed")
                self.assertEqual(client.post(f"/api/v2/projects/{PROJECT_ID}/agent/jobs",json={"execution_mode":"model_assisted_multiturn","provider":"nvidia"}).status_code,422)
