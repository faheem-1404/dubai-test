import os, tempfile, unittest, time
from unittest.mock import patch
from pathlib import Path
import httpx
import pymupdf
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.synthetic_project import PROJECT_ID
from backend.change_detector import render_pdf_change_overlay
from backend import ai_provider as ai


class ReviewTests(unittest.TestCase):
    def test_provider_jobs(self):
        for provider in ("groq","gemini"):
            env=dict(PLOTLINE_TEST_FIXTURES="1",PLOTLINE_IGNORE_DOTENV="1",PLOTLINE_ALLOWED_PROVIDERS=provider,
                     PLOTLINE_ENABLE_MODEL_ASSIST="1",PLOTLINE_BASE_URL="",PLOTLINE_ALLOW_PROVIDER_FALLBACK="0",
                     GROQ_API_KEY="test-groq",GEMINI_API_KEY="test-gemini",PLOTLINE_AI_PROVIDER="deterministic_fallback")
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,env),TestClient(create_app(Path(tmp))) as c:
                url="/api/v2/projects/"+PROJECT_ID+"/agent/jobs"
                body=dict(provider=provider,execution_mode="model_assisted_multiturn",max_model_calls=1)
                self.assertEqual(c.post(url,json=body).status_code,422)
                requests=[]
                def simulate(req):
                    requests.append(req)
                    msg={"content":'{"status":"ok"}'}
                    return httpx.Response(200,json={"choices":[{"message":msg}],"candidates":[{"content":{"parts":[{"text":msg["content"]}]}}]})
                def run(*args,**kwargs):
                    with ai.provider_policy_scope(provider_override=kwargs["provider_override"]):
                        return {"ok":ai._invoke_llm("Return JSON","test",128,True)["ok"]}
                with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)), patch("backend.v2_router.run_investigation",side_effect=run):
                    response=c.post(url,json={**body,"share_with":provider})
                    self.assertEqual(response.status_code,202,response.text)
                    for _ in range(80):
                        state=c.get(url+"/"+response.json()["id"]).json()
                        if state["status"] in ("completed","failed"):break
                        time.sleep(.1)
                    self.assertTrue(state["result"]["ok"],state)
                    self.assertEqual(len(requests),1)
                    self.assertEqual(requests[0].url.host,"api.groq.com" if provider=="groq" else "generativelanguage.googleapis.com")
                    self.assertIn("test-"+provider,requests[0].headers["authorization" if provider=="groq" else "x-goog-api-key"])

    def test_note_filter_and_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths=[]
            for i in range(3):
                path=Path(tmp)/f"{i}.pdf"
                paths.append(path)
                with pymupdf.open() as doc:
                    page=doc.new_page(width=600,height=400)
                    x=10 if i==2 else 0
                    page.draw_rect((100+x,90,300+x,285))
                    page.draw_line((120+x,121),(250+x,263))
                    page.insert_text((40+x,37),"Baseline" if not i else "Revision two")
                    doc.save(path)
            def diff(index,hide):
                return render_pdf_change_overlay(paths[0],paths[index],hide_text=hide)[1]
            self.assertGreater(diff(1,False)["changed_pixel_count"],0)
            self.assertEqual(diff(1,True)["changed_pixel_count"],0)
            self.assertIn("translation_adjusted",diff(2,True)["alignment_status"])

    def test_reject_unknown_observation(self):
        self.check_groq_review(False)

    def test_full_groq_review_path(self):
        self.check_groq_review(True)

    def test_first_action_requires_observation(self):
        self.check_groq_review(True,early_plan=True)

    def check_groq_review(self, valid, early_plan=False):
        import json
        from scripts.check_groq_review import review
        requests=[]
        def simulate(req):
            requests.append(req)
            action={"action":"call_tool","tool_name":"evaluate_accessibility","tool_args":{},"rationale":"Check the pedestrian route"}
            if early_plan and len(requests)==1:
                action={"action":"revise_plan","plan_update":["evaluate_accessibility"],"rationale":"Plan a check"}
            if len(requests)==2 and not early_plan:
                action["tool_name"]="compare_drawing_revisions"
            elif len(requests)==3:
                action["tool_name"]="detect_undeclared_changes"
            if len(requests)==4:
                data=json.loads(json.loads(req.content)["messages"][-1]["content"])
                obs=next(o for o in data["state"]["observations"] if o["domain"]=="accessibility")
                action={"interpretations":[{"interpretation_type":"review_accessibility_impact","domain":"accessibility",
                         "observation_ids":[obs["observation_id"] if valid else "UNKNOWN"],"priority":"high"}]}
            return httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":{"content":json.dumps(action)}}]})
        ai.reset_provider_quota_state()
        self.addCleanup(ai.reset_provider_quota_state)
        with patch.dict(os.environ,GROQ_API_KEY="fixture",PLOTLINE_IGNORE_DOTENV="1"), ai.simulated_http_transport_scope(httpx.MockTransport(simulate)):
            report=review()
        self.assertFalse(report["verified"])
        self.assertTrue(report["saved"])
        self.assertGreater(len(requests),0,report)
        self.assertLessEqual(len(requests),4)
        self.assertGreater(report["model_selected_tools"],0,report)
        self.assertEqual(report["correction_calls"],int(early_plan),report)
        self.assertEqual(report["synthesis_calls"],1,report)
        self.assertEqual(report["model_summary_accepted"],valid,report)
