"""Discover a listed chat model, verify a synthetic response, then store only its ID."""
import os
from pathlib import Path
import re
import sys

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.ai_provider import _get_config
from scripts.provider_live_smoke import initial_nvidia_validation

CACHE = ROOT / "backend" / "data" / "nvidia-verified.txt"
# Previously unavailable on this installation. Do not keep requesting them.
EXCLUDE = {"meta/llama-3.3-70b-instruct", "openai/gpt-oss-120b",
           "nvidia/nemotron-3-ultra-550b-a55b","nvidia/nemotron-3-super-120b-a12b"}


def candidates(rows):
    names = {r.get("id") for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}
    eligible = [m for m in names if re.fullmatch(r"[a-z0-9.-]+/[a-z0-9._-]+", m)
                and m not in EXCLUDE and ("instruct" in m or "nemotron-3" in m)
                and not re.search(r"embed|rerank|guard|vision|ocr|reward|speech|audio|safety|code|vl-", m)]
    return sorted(eligible, key=lambda m: ("instruct" not in m, "70b" not in m,
                                           "nemotron" not in m, m))


def main():
    cfg = _get_config("nvidia")
    if not cfg["has_key"] or not cfg["model_assist_enabled"]:
        print("Missing NVIDIA_API_KEY or model assistance disabled.")
        return 1
    try:
        response = httpx.get("https://integrate.api.nvidia.com/v1/models",
                             headers={"Authorization":"Bearer "+cfg["_api_key"]}, timeout=20)
        if response.status_code != 200:
            print("Model list failed. HTTP", response.status_code, "No inference attempted.")
            return 1
        models = candidates(response.json()["data"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        print("Unable to read NVIDIA model list.",type(exc).__name__)
        return 1
    if not models:
        print("No matching chat models listed. No configuration changes.")
        return 1
    for model in models[:2]:
        print("Testing",model,flush=True)
        os.environ["PLOTLINE_NVIDIA_MODEL"] = model
        result = initial_nvidia_validation(1)["phases"]["probe"]
        if result["passed"]:
            CACHE.parent.mkdir(parents=True,exist_ok=True)
            temp = CACHE.with_suffix(".tmp")
            temp.write_text(model,encoding="ascii")
            temp.replace(CACHE)
            print("Verified",model,"Restart Open Plotline NVIDIA.cmd to use this model.")
            return 0
        print("Probe failed",result.get("http_status"),result.get("error_category"),
              "request ID",result.get("request_id"))
        if result.get("http_status") not in (404,410):
            break
    print("No new model verified. Model listing does not guarantee inference access.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
