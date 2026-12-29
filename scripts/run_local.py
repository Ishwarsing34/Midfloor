"""Start everything on this computer with one command: python scripts/run_local.py

It always uses the local LiveKit server, even if .env holds LiveKit Cloud keys, because
LiveKit Cloud cannot send its room updates to a backend on a home computer. Ctrl+C stops it.
Add --dev while changing the website, so edits show at once (this needs more memory).
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env = dict(os.environ)
for line in (ROOT / ".env.example").read_text("utf-8").splitlines():
    if re.match(r"LIVEKIT_(URL|API_KEY|API_SECRET)=", line):
        name, value = line.split("=", 1)
        env[name] = value.strip()

windows = sys.platform == "win32"
if windows:  # Docker's address changes after a restart, and a wrong one means calls without sound
    found = re.search(r"vEthernet \(WSL.*?IPv4[^:]*: ([\d.]+)", subprocess.run("ipconfig", capture_output=True, text=True, errors="replace").stdout, re.S)
    if found:
        env["LIVEKIT_NODE_IP"] = found[1]

if subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, env=env).returncode:
    sys.exit("Docker did not start the database and LiveKit. Is Docker Desktop open?")

# A busy home computer can freeze Asha for several seconds. That is not a crash.
env.setdefault("AGENT_SILENCE_SECONDS", "15")
# A fresh Asha can need over a minute to load here, for example when calling again straight away.
env.setdefault("AGENT_JOIN_SECONDS", "150")
# The visitor limits are for the live site.
env["FREE_CALLS_PER_SESSION"] = env["CALLS_PER_SESSION"] = "200"

npm = "npm.cmd" if windows else "npm"
if not (ROOT / "web/node_modules").exists():
    subprocess.run([npm, "install"], cwd=ROOT / "web", check=True)

# The built site needs far less memory than the development server. Build only when something changed.
web = ROOT / "web"
sources = [f for folder in ("app", "components", "lib", "public") for f in (web / folder).rglob("*") if f.is_file()]
sources += [f for name in ("package.json", "next.config.ts", ".env.local") if (f := web / name).exists()]
built = web / ".next/BUILD_ID"
if "--dev" not in sys.argv and (not built.exists() or built.stat().st_mtime < max(f.stat().st_mtime for f in sources)):
    subprocess.run([npm, "run", "build"], cwd=web, check=True)

parts = {
    "backend": ["uv", "run", "uvicorn", "app.main:app", "--port", "8010", "--host", "0.0.0.0"],
    "agent": ["uv", "run", "python", "-m", "livekit.agents", "start", "main.py"],
    "web": [npm, "run", "dev" if "--dev" in sys.argv else "start"],
}
running = {}
try:
    for folder, command in parts.items():
        running[folder] = subprocess.Popen(command, cwd=ROOT / folder, env=env)
    print("\nMidfloor is starting. Open http://localhost:3010 in about a minute. Ctrl+C stops it.\n", flush=True)
    while True:
        for folder, process in running.items():
            if process.poll() is not None:
                sys.exit(f"{folder} stopped. Its last lines above say why.")
        time.sleep(1)
except KeyboardInterrupt:
    print("Stopping.")
finally:
    for process in running.values():
        if process.poll() is None:
            if windows:  # uv and npm start child programs, which must stop too
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            else:
                process.terminate()
