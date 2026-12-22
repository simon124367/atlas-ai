#!/usr/bin/env python3
"""Set up and start ATLAS AI:  python start.py      Check every data source:  python start.py check"""
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API, WEB, ENV = ROOT / "backend", ROOT / "frontend", ROOT / ".env"
WIN = os.name == "nt"
PY = API / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")


def stop(msg):
    print("\n" + msg)
    sys.exit(1)


def read_env():
    out = {}
    for ln in ENV.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"\s*([A-Z_]+)\s*=\s*(.*?)\s*$", ln):
            out[m[1]] = m[2].strip("\"'")
    return out


def put_env(key, value):
    t = ENV.read_text(encoding="utf-8")
    ENV.write_text(re.sub(rf"(?m)^{key}=.*$", lambda _: f"{key}={value}", t), encoding="utf-8")


def fresh(stamp, *files):
    s = ROOT / stamp
    return s.exists() and all(s.stat().st_mtime >= f.stat().st_mtime for f in files)


def main():
    if sys.version_info < (3, 11):
        stop("ATLAS needs Python 3.11 or newer: https://www.python.org/downloads/")
    npm = shutil.which("npm")
    if not npm:
        stop("ATLAS needs Node.js 20.9 or newer: https://nodejs.org")
    if not ENV.exists():
        shutil.copy(ROOT / ".env.example", ENV)
    env = read_env()
    if not env.get("SEC_CONTACT_EMAIL"):
        print("The SEC asks every automated tool for a contact email. It is only sent to the SEC and other data sources with each request.")
        mail = input("Your email: ").strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
            stop("That doesn't look like an email address. Run this again.")
        put_env("SEC_CONTACT_EMAIL", mail)
    if not env.get("ATLAS_INTERNAL_TOKEN"):
        put_env("ATLAS_INTERNAL_TOKEN", secrets.token_hex(24))
    env = {**os.environ, **{k: v for k, v in read_env().items() if v}}

    if not PY.exists():
        print("Creating the Python environment")
        subprocess.run([sys.executable, "-m", "venv", str(API / ".venv")], check=True)
    if not fresh("backend/.venv/.done", API / "requirements.txt"):
        print("Installing the data server. This takes a minute the first time")
        subprocess.run([str(PY), "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=API, check=True)
        (API / ".venv" / ".done").touch()
    if "check" in sys.argv:
        sys.exit(subprocess.run([str(PY), "-m", "app.livecheck"], cwd=API, env=env).returncode)
    if not fresh("frontend/node_modules/.done", WEB / "package-lock.json"):
        print("Installing the web app")
        subprocess.run([npm, "ci"], cwd=WEB, check=True)
        (WEB / "node_modules" / ".done").touch()
    src = [f for d in ("app", "components", "lib") for f in (WEB / d).rglob("*") if f.is_file()]
    if not fresh("frontend/.next/BUILD_ID", WEB / "package-lock.json", WEB / "proxy.ts", *src):
        print("Building the web app")
        subprocess.run([npm, "run", "build"], cwd=WEB, check=True)

    env["ATLAS_API_URL"] = "http://127.0.0.1:8000"
    procs = [subprocess.Popen([str(PY), "-m", "uvicorn", "app.main:app", "--port", "8000", "--log-level", "warning"], cwd=API, env=env),
             subprocess.Popen(["node", str(WEB / "node_modules/next/dist/bin/next"), "start", "-p", "3000", "-H", "127.0.0.1"], cwd=WEB, env=env)]
    try:
        for _ in range(60):
            if any(p.poll() is not None for p in procs):
                stop("One of the servers stopped. The lines above say why. If a port is in use, close the other program using 3000 or 8000.")
            try:
                urllib.request.urlopen("http://127.0.0.1:3000/icon.svg", timeout=2)
                urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2)
                break
            except OSError:
                time.sleep(1)
        print("\nATLAS AI is running at http://localhost:3000    Press Ctrl+C to stop.")
        webbrowser.open("http://localhost:3000")
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
