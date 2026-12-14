"""The app's own tool environment: built automatically, never by hand.

The prep stages need PROPKA, PDB2PQR, ProMod3, OpenEye and RDKit. They don't
all install with pip (ProMod3 and OpenEye are conda packages), so the app builds
one conda environment from app/environment.yml into app/.runtime/env, the first
time the server starts. It uses conda, mamba or micromamba if the machine has
one; otherwise it downloads micromamba (a single file) into app/.runtime/bin.

Standard library only, like server.py. The build runs in a background thread;
until it's done, require() raises ToolsNotReady with a message for the page.
Editing environment.yml makes the next start rebuild it.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
RUNTIME = APP / ".runtime"
ENV = RUNTIME / "env"
SPEC = APP / "environment.yml"
STAMP = ENV / ".built-from"
LOG = RUNTIME / "setup.log"
LOCK = RUNTIME / "building.pid"

MICROMAMBA = {
    ("Darwin", "arm64"): "osx-arm64",
    ("Darwin", "x86_64"): "osx-64",
    ("Linux", "x86_64"): "linux-64",
    ("Linux", "aarch64"): "linux-aarch64",
}

_lock = threading.Lock()
_state = {"building": False, "started": None, "error": None}


class ToolsNotReady(LookupError, RuntimeError):
    """The environment is still being built, or the build failed."""


def spec_hash():
    return hashlib.sha256(SPEC.read_bytes()).hexdigest()


def python_path():
    return ENV / "bin" / "python"


def ready():
    return python_path().exists() and STAMP.exists() and STAMP.read_text().strip() == spec_hash()


def _installer():
    """A conda-compatible installer: one already on this machine, else micromamba."""
    candidates = [os.environ.get("MAMBA_EXE"), os.environ.get("CONDA_EXE"),
                  shutil.which("micromamba"), shutil.which("mamba"), shutil.which("conda")]
    for root in ("miniforge3", "mambaforge", "miniconda3", "anaconda3"):
        candidates.append(str(Path.home() / root / "bin" / "conda"))
    candidates.append(str(RUNTIME / "bin" / "micromamba"))
    for path in candidates:
        if path and Path(path).is_file():
            return path

    key = (platform.system(), platform.machine())
    if key not in MICROMAMBA:
        raise ToolsNotReady(f"Can't set up tools on {key[0]} {key[1]}: install conda and restart the server.")
    url = f"https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-{MICROMAMBA[key]}"
    target = RUNTIME / "bin" / "micromamba"
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "hackathon-starter-app"})
    with urllib.request.urlopen(request, timeout=120) as resp, open(target, "wb") as out:
        shutil.copyfileobj(resp, out)
    target.chmod(0o755)
    return str(target)


def _other_build_running():
    """Another server process (on another port, say) is building right now."""
    try:
        pid = int(LOCK.read_text())
        os.kill(pid, 0)
        return pid != os.getpid()
    except (OSError, ValueError):
        return False


def _build():
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        if _other_build_running():
            # Wait for it rather than build the same folder twice.
            while _other_build_running():
                time.sleep(5)
            if ready():
                return
        LOCK.write_text(str(os.getpid()))
        installer = _installer()
        if ENV.exists():
            shutil.rmtree(ENV)  # built from an older environment.yml
        name = Path(installer).name
        if name == "micromamba":
            cmd = [installer, "create", "-y", "-p", str(ENV), "-f", str(SPEC),
                   "-r", str(RUNTIME / "mamba-root")]
        elif name == "mamba":
            cmd = [installer, "env", "create", "-y", "-p", str(ENV), "-f", str(SPEC)]
        else:
            cmd = [installer, "env", "create", "-p", str(ENV), "-f", str(SPEC)]
        with open(LOG, "w") as log:
            log.write(" ".join(cmd) + "\n")
            log.flush()
            done = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        if done.returncode != 0 or not python_path().exists():
            raise RuntimeError(f"installer exited {done.returncode}; see {LOG}")
        STAMP.write_text(spec_hash())
        print(f"Tools ready in {ENV}", flush=True)
    except Exception as err:
        _state["error"] = str(err)
        print(f"Tool setup failed: {err}", flush=True)
    finally:
        _state["building"] = False
        if LOCK.exists() and LOCK.read_text().strip() == str(os.getpid()):
            LOCK.unlink()


def ensure_started():
    """Start building in the background unless it's built or already building."""
    with _lock:
        if ready() or _state["building"]:
            return
        _state.update(building=True, started=time.time(), error=None)
    print(f"Setting up tools in {ENV} (first run: a few minutes)…", flush=True)
    threading.Thread(target=_build, daemon=True).start()


def status():
    elapsed = int(time.time() - _state["started"]) if _state["started"] else 0
    return {"ready": ready(), "building": _state["building"], "elapsed": elapsed,
            "error": _state["error"], "env": str(ENV)}


def require():
    """The environment's Python, or ToolsNotReady with what's happening."""
    if ready():
        return str(python_path())
    ensure_started()
    if _state["error"]:
        raise ToolsNotReady(f"Tool setup failed: {_state['error']}. Restart the server to try again.")
    minutes = int(time.time() - _state["started"]) // 60
    raise ToolsNotReady(
        "The app is still installing its tools (first run only, a few minutes; "
        f"{minutes} min so far). Try again shortly.")
