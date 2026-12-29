"""Run a bounded, project-free provider check."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import ai_provider as ai


def check(provider):
    cfg=ai._get_config(provider)
    if not cfg["has_key"]:
        print(provider,"key missing")
        return False
    if cfg["base_url"].rstrip("/") not in ("",ai.DEFAULT_PROVIDER_BASE_URLS[provider]):
        print("Use the official provider URL.")
        return False
    with ai.provider_policy_scope(provider_override=provider), ai.live_inference_scope(authorized=True), ai.investigation_budget_scope(max_calls=1):
        result=ai._invoke_llm("Return only a JSON object.",'Return {"status":"ok"}',512,True)
    try:
        valid=json.loads(result.get("text") or "{}")=={"status":"ok"}
    except ValueError:
        valid=False
    passed=bool(valid and result.get("ok") and result.get("inference_provenance")=="validated_live_inference")
    print(json.dumps({"model":cfg["model"],"passed":passed,**{k:result.get(k) for k in ("provider_status","http_status","error_category","request_id","inference_provenance")}},indent=2))
    return passed


if __name__=="__main__":
    provider=sys.argv[1] if len(sys.argv)>1 else "groq"
    if provider not in ("groq","gemini"):
        sys.exit(2)
    os.environ.update(PLOTLINE_IGNORE_DOTENV="0",PLOTLINE_ENABLE_MODEL_ASSIST="1",PLOTLINE_ALLOWED_PROVIDERS=provider,PLOTLINE_ALLOW_PROVIDER_FALLBACK="0",PLOTLINE_AI_PROVIDER=provider)
    sys.exit(0 if check(provider) else 1)
