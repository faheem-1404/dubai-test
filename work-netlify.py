import os
from pathlib import Path

origin = os.environ.get("PLOTLINE_API_ORIGIN", "").rstrip("/")
if not origin.startswith("https://"):
    raise SystemExit("Set PLOTLINE_API_ORIGIN to the HTTPS origin of your hosted Plotline API.")
redirects = Path("frontend/dist/_redirects")
redirects.write_text(
    f"/api/* {origin}/api/:splat 200\n/* /index.html 200\n",
    encoding="utf-8",
)
