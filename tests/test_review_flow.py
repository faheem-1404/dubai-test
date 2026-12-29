import tempfile,os,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.synthetic_project import PROJECT_ID


class ReviewFlow(unittest.TestCase):
    def test_draft_and_revision_reassessment(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"PLOTLINE_IGNORE_DOTENV":"1","PLOTLINE_TEST_FIXTURES":"1","PLOTLINE_ENABLE_MODEL_ASSIST":"0"}),TestClient(create_app(Path(tmp))) as client:
            root="/api/v2/projects/"+PROJECT_ID
            def post(path,**body):
                response=client.post(root+path,json=body)
                self.assertTrue(response.is_success,response.text[:500])
                return response.json()
            post("/revisions/activate",revision_id="REV-08B",run_agent=False)
            sim=post("/scenarios/simulate",requested_center_x_m=17.0,requested_width_m=6.0,max_candidates=3)
            post("/records/issue",title="Check entry",status="Resolved",evidence="Signed drawing")
            post("/records/requirement",title="Check ramp",status="Confirmed")
            draft=post("/scenarios/"+sim["id"]+"/apply",alternative_id=sim["alternatives"][0]["id"],save_as_draft=True)
            self.assertEqual(client.get(root).json()["active_revision"]["id"],"REV-08B")
            post("/revisions/"+draft["draft_id"]+"/promote",confirmed=True)
            self.assertEqual(client.get(root).json()["active_revision"]["id"],draft["draft_id"])
            for kind,status in (("issue","Reopened"),("requirement","Reassessment required")):
                self.assertEqual(client.get(root+"/records?kind="+kind).json()[0]["payload"]["status"],status)

    def test_background_model_is_opt_in_and_bounded(self):
        import time
        env={"PLOTLINE_TEST_FIXTURES":"1","PLOTLINE_IGNORE_DOTENV":"1","PLOTLINE_ALLOWED_PROVIDERS":"ollama,deterministic_fallback","PLOTLINE_ENABLE_MODEL_ASSIST":"1","PLOTLINE_ALLOW_PROVIDER_FALLBACK":"0","PLOTLINE_BASE_URL":"http://127.0.0.1:11434"}
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,env),TestClient(create_app(Path(tmp))) as client:
            url="/api/v2/projects/"+PROJECT_ID+"/agent/jobs"
            body={"execution_mode":"model_assisted_multiturn","provider":"ollama","max_model_calls":99}
            self.assertEqual(client.post(url,json={**body,"provider":"nvidia"}).status_code,422)
            with patch("backend.v2_router.run_investigation",return_value={"steps":[]}) as run:
                response=client.post(url,json=body)
                self.assertEqual(response.status_code,202,response.text)
                for _ in range(50):
                    state=client.get(url+"/"+response.json()["id"]).json()
                    if state["status"] in ("completed","failed"):break
                    time.sleep(.1)
                self.assertEqual(state["status"],"completed",state)
                self.assertEqual(run.call_args.kwargs["provider_override"],"ollama")
                self.assertEqual(run.call_args.kwargs["max_model_calls"],6)

    def test_nvidia_requires_per_job_confirmation(self):
        import time
        from backend import ai_provider as ai
        env={"PLOTLINE_IGNORE_DOTENV":"1","PLOTLINE_TEST_FIXTURES":"1","PLOTLINE_ENABLE_MODEL_ASSIST":"1",
             "PLOTLINE_ALLOWED_PROVIDERS":"deterministic_fallback,nvidia","NVIDIA_API_KEY":"test-only",
             "PLOTLINE_AI_PROVIDER":"deterministic_fallback","PLOTLINE_NVIDIA_MODEL":"nvidia/nemotron-3-ultra-550b-a55b"}
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,env),TestClient(create_app(Path(tmp))) as client:
            url="/api/v2/projects/"+PROJECT_ID+"/agent/jobs"
            body={"execution_mode":"model_assisted_multiturn","provider":"nvidia","max_model_calls":99}
            self.assertEqual(client.post(url,json=body).status_code,422)
            def check(*args,**kwargs):
                self.assertEqual(kwargs["provider_override"],"nvidia")
                self.assertEqual(kwargs["max_model_calls"],6)
                self.assertTrue(ai._authorize_outbound_inference(ai._get_config("nvidia"))[0])
                return {"steps":[]}
            with patch("backend.v2_router.run_investigation",side_effect=check) as run:
                response=client.post(url,json={**body,"authorize_nvidia":True})
                self.assertEqual(response.status_code,202,response.text)
                for _ in range(50):
                    state=client.get(url+"/"+response.json()["id"]).json()
                    if state["status"] in ("completed","failed"):break
                    time.sleep(.1)
                self.assertEqual(state["status"],"completed",state)
                run.assert_called_once()
                self.assertFalse(ai._authorize_outbound_inference(ai._get_config("nvidia"))[0])
