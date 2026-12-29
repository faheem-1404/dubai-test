# NVIDIA validation

## Evidence

- Prior user-run probe: one HTTP attempt, 786.06 ms, request ID `ae816839-2160-4609-a58a-4e2207b35945`, generic `http_error`. The original smoke script omitted the numerical HTTP status.
- This implementation pass exposes the HTTP status, request ID, model, provider and a restricted error summary. Known request parameter names and error codes are returned only when they match the explicit protocol allowlist. Raw provider error bodies are excluded to avoid disclosing credentials or echoed input.
- Mocked NVIDIA adapter suite: 8 tests passed, including a table-driven matrix for HTTP 400, 401, 403, 404, 405, 408, 413, 415, 422, 429, 500, 502, 503 and 504.
- One additional explicitly authorised synthetic attempt from the managed environment returned `network_error` in 933.12 ms. No HTTP status or request ID was received. Inference provenance: none. Zero successful generations.
- This pass consumed 1 attempt out of the 15 additional attempts authorised in the brief. No other provider was invoked.

## Next validation

From the user's own network-enabled PowerShell, use a one-call probe to obtain the numerical status. Do not disclose the API key.

```powershell
$env:PLOTLINE_IGNORE_DOTENV="0"
$env:PLOTLINE_ENABLE_MODEL_ASSIST="1"
$env:PLOTLINE_AI_PROVIDER="nvidia"
.\.venv\Scripts\python.exe scripts\provider_live_smoke.py --provider nvidia --initial-validation --authorize-live --max-calls 1
```

If the problem remains, use the exact code and request ID to determine the appropriate remediation. An HTTP response alone does not establish successful inference. Paired adaptation remains unverified. Do not use another 15-call budget without accounting for prior attempts.
