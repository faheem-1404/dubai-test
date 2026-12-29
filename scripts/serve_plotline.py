"""Keep Plotline in the invoking terminal and bind a free loopback port atomically."""
import argparse
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

ROOT = Path(__file__).resolve().parents[1]


def frontend_outdated(root: Path) -> bool:
    frontend = root / "frontend"
    index = frontend / "dist" / "index.html"
    if not index.is_file():
        return True
    built = index.stat().st_mtime_ns
    inputs = [frontend / "index.html", frontend / "vite.config.ts", root / "package-lock.json"]
    inputs.extend((frontend / "src").rglob("*"))
    return any(path.is_file() and path.stat().st_mtime_ns > built for path in inputs)


def bind_loopback(preferred: int) -> socket.socket:
    # Keep the chosen socket open until Uvicorn takes ownership; no check/bind race.
    for port in [*range(preferred, min(preferred + 11, 65536)), 0]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
            if sock.getsockname()[1] != preferred:
                print(f"Port {preferred} unavailable; using {sock.getsockname()[1]} instead.", flush=True)
            return sock
        except OSError:
            sock.close()
    raise RuntimeError("Could not bind any local port.")


def announce_ready(server: uvicorn.Server, url: str, open_browser: bool) -> None:
    # Ignore system proxy settings for local readiness traffic.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 60
    while not server.should_exit and time.monotonic() < deadline:
        if server.started:
            try:
                with opener.open(url + "/", timeout=3) as response:
                    html = response.read()
                    if response.status != 200 or b'id="root"' not in html:
                        raise RuntimeError("Frontend HTML is unavailable")
                with opener.open(url + "/api/v2/projects", timeout=3) as response:
                    if response.status != 200:
                        raise RuntimeError("Project API is unavailable")
                print(f"\nPlotline is ready: {url}\nKeep this terminal open. Press Ctrl+C to stop.\n", flush=True)
                if open_browser:
                    try:
                        webbrowser.open(url)
                    except Exception:
                        print(f"Open {url} manually in your browser.", flush=True)
                return
            except (OSError, RuntimeError):
                pass
        time.sleep(0.25)
    if not server.should_exit:
        print(f"Readiness check did not complete. Check server output; attempted {url}.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--open-browser", action="store_true")
    parser.add_argument("--ensure-build", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    if args.ensure_build and frontend_outdated(ROOT):
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            parser.error("Install Node.js with npm to rebuild the updated interface.")
        print("Updating the Plotline interface...", flush=True)
        if subprocess.run([npm, "run", "build"], cwd=ROOT).returncode:
            parser.error("Build failed. See the output above.")
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        parser.error("Frontend build missing. Run npm run build first.")
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    with bind_loopback(args.port) as sock:
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        os.environ["PLOTLINE_WEB_ORIGIN"] = url
        print(f"Starting Plotline at {url}", flush=True)
        server = uvicorn.Server(uvicorn.Config("backend.app:app", host="127.0.0.1", port=port))
        threading.Thread(target=announce_ready, args=(server, url, args.open_browser), daemon=True).start()
        server.run(sockets=[sock])
        return 0 if server.started else 1


if __name__ == "__main__":
    raise SystemExit(main())
