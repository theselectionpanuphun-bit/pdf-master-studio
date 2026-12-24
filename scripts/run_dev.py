"""Run the web edition locally: API (serving the built UI) and one worker.

    .venv/Scripts/python.exe scripts/run_dev.py [--port 8000] [--ui]

--ui also starts Vite with hot reload on http://127.0.0.1:5173. Ctrl+C stops everything.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8000)
    a.add_argument("--ui", action="store_true")
    o = a.parse_args()
    env = {**os.environ, "PYTHONUTF8": "1", "PMS_PARENT_PID": str(os.getpid()),
           "PYTHONPATH": os.pathsep.join([str(ROOT / "packages"), str(ROOT)])}
    run = lambda *c, **k: subprocess.Popen(list(c), env=env, cwd=k.get("cwd", ROOT))  # noqa: E731
    subprocess.run([sys.executable, "-m", "apps.api.manage"], env=env, cwd=ROOT, check=True)
    procs = [run(sys.executable, "-m", "uvicorn", "apps.api.main:asgi", "--factory", "--port", str(o.port)),
             run(sys.executable, "-m", "batch_engine.worker")]
    if o.ui:
        procs.append(run("npx.cmd" if os.name == "nt" else "npx", "vite", cwd=ROOT / "apps/web"))
    print(f"http://127.0.0.1:{5173 if o.ui else o.port}", flush=True)
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()


if __name__ == "__main__":
    main()
