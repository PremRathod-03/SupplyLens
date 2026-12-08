import os
import shutil
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
values = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines()
              if "=" in line and not line.startswith("#"))
port = os.environ.get("BACKEND_PORT", values.get("BACKEND_PORT", "8000"))
children = []
try:
    children.append(subprocess.Popen(["uv", "run", "uvicorn", "app.main:create_app",
        "--factory", "--reload", "--port", port], cwd=root / "backend"))
    children.append(subprocess.Popen([shutil.which("npm") or "npm", "run", "dev"], cwd=root / "frontend"))
    while all(child.poll() is None for child in children):
        time.sleep(0.3)
    raise SystemExit(next(child.returncode for child in children if child.returncode is not None))
except KeyboardInterrupt:
    pass
finally:
    for child in children:
        if child.poll() is None:
            child.terminate()
    for child in children:
        child.wait()
