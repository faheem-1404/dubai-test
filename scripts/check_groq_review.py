"""Verify a complete review using disposable PDFs and a disposable database."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def review():
    with tempfile.TemporaryDirectory() as folder:
        from unittest.mock import patch
        with patch.dict(os.environ, PLOTLINE_DATA=folder, PLOTLINE_TEST_FIXTURES="0",
                        PLOTLINE_AI_PROVIDER="deterministic_fallback", PLOTLINE_ENABLE_MODEL_ASSIST="1",
                        PLOTLINE_ALLOWED_PROVIDERS="deterministic_fallback,groq",
                        PLOTLINE_ALLOW_PROVIDER_FALLBACK="0", PLOTLINE_MAX_MODEL_CALLS="4"):
            from fastapi.testclient import TestClient
            from backend.app import create_app
            from tests.test_pdf_vector_ingestion import make_independent_site_pdf
            with TestClient(create_app(Path(folder))) as client:
                def post(url, **kwargs):
                    response = client.post(url, **kwargs)
                    response.raise_for_status()
                    return response.json()
                root = "/api/v2/projects"
                url = root + "/" + post(root+"/custom", json={"name":"Groq review check"})["id"]
                for code, x, note in [("R01",12,"Baseline plan."), ("R02",22,"Minor internal bedroom modification.")]:
                    data = make_independent_site_pdf(driveway_cx_m=x, driveway_w_m=6, revision_note=note)
                    preview = post(url+"/pdf/extract",files={"file":(code+".pdf",data,"application/pdf")})
                    post(url+"/pdf/commit-revision",json={"upload_id":preview["upload_id"],"revision_code":code,
                         "stated_description":note,"drawing_id":"A-101"})
                changes=client.get(url+"/changes").json()
                driveway=next((c for c in changes["changes"] if c["element_id"]=="EL-DRIVEWAY"),{})
                detected=driveway.get("declared") is False and abs((driveway.get("delta_m") or 0)-10)<0.05
                if not detected:
                    raise RuntimeError("Expected undeclared 10 m change missing. No provider request sent.")
                print("Verified the 10 m driveway change. Running Ask Plotline...",flush=True)
                jobs=url+"/agent/jobs"
                job=post(jobs,json={"provider":"groq","share_with":"groq","max_model_calls":4,
                    "execution_mode":"model_assisted_multiturn",
                    "goal":"Compare R01 and R02. Identify undeclared changes and check pedestrian accessibility."})
                for _ in range(720):
                    state=client.get(jobs+"/"+job["id"]).json()
                    if state["status"] in ("completed","failed","cancelled","interrupted"):
                        break
                    time.sleep(.25)
                if state["status"]!="completed":
                    raise RuntimeError("Review did not complete: "+state["status"])
                run=state["result"]
                trace=run.get("investigation_trace") or {}
                stored=any(r["id"]==run["id"] for r in client.get(url+"/agent/runs").json())
                live=run["inference_provenance"]=="validated_live_inference" and trace.get("actual_provider")=="groq"
                return dict(verified=bool(stored and live and run["model_selected_validated_tools"] and
                            run["final_model_synthesis_accepted"]), saved=stored, provider=run["provider"],
                            provenance=run["inference_provenance"], attempts=trace.get("actual_http_attempts"),
                            provider_status=run.get("provider_status"), model_selected_tools=run["model_selected_validated_tools"],
                            decisions_after_observation=run["model_decisions_after_observation"],
                            decision_calls=trace.get("decision_calls"),
                            correction_calls=trace.get("correction_calls"),
                            decision_actions=trace.get("decision_actions"),
                            tool_executions=run["model_selected_tool_executions"],
                            rejected_decisions=run["rejected_model_decisions"],
                            rejection_reasons=[a.get("reason") for a in run.get("rejected_actions",[])],
                            synthesis_calls=trace.get("synthesis_calls"),
                            synthesis_reason=trace.get("synthesis_reason"),
                            model_summary_accepted=run["final_model_synthesis_accepted"],
                            stopping_reason=run["stopping_reason"])


if __name__=="__main__":
    if sys.argv[1:] != ["--authorize-live"]:
        sys.exit("Use --authorize-live for up to four Groq requests.")
    os.environ["PLOTLINE_IGNORE_DOTENV"]="0"
    report=review()
    print(json.dumps(report,indent=2))
    sys.exit(0 if report["verified"] else 1)
