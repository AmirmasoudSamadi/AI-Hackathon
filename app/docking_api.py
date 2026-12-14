"""Local docking jobs and downloads for the web app."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import gettempdir
import threading
import time
import uuid

from ligand_api import python_for

RECEPTORS = ("9GNO", "9GOP", "9GP3")
WORKER = Path(__file__).with_name("docking_worker.py")
ROOT = Path(os.environ.get("DOCKING_RESULTS", str(Path(gettempdir()) / "cdk2-docking-results")))
TOKEN = re.compile(r"[0-9a-f]{32}")
POSE = re.compile(r"c[12]-9G(?:NO|OP|P3)-(?:pocket|template)")
FILE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}")
POOL = ThreadPoolExecutor(max_workers=1)
LOCK = threading.Lock()
PENDING = set()


def write_json(path, payload):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload))
    temporary.replace(path)


def directory(job):
    if not TOKEN.fullmatch(job):
        raise ValueError("Unknown docking job.")
    path = ROOT / job
    if not path.is_dir():
        raise ValueError("Docking job not found.")
    return path


def status(job):
    try:
        return json.loads((directory(job) / "status.json").read_text())
    except FileNotFoundError as error:
        raise ValueError("Docking job not found.") from error


def artifact(job, pose, name):
    if not POSE.fullmatch(pose) or not FILE.fullmatch(name):
        raise ValueError("Unknown docking file.")
    path = directory(job) / pose / name
    if not path.is_file():
        raise ValueError("Docking file not found.")
    return path


def _execute(path, request):
    try:
        python = python_for("cdk2-docking", "DOCKING_PYTHON")
        payload = dict(request, path=str(path), cache=os.environ.get("DOCKING_CACHE", str(ROOT / ".references")))
        with (path / "worker.log").open("w") as log:
            result = subprocess.run([python, "-B", str(WORKER)], input=json.dumps(payload),
                                    stdout=log, stderr=subprocess.STDOUT, text=True, timeout=1800)
        if result.returncode:
            current = status(path.name)
            if current.get("status") != "error":
                write_json(path / "status.json", {"status": "error", "message":
                           "Docking worker failed; verify the docking environment and native dependencies."})
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        write_json(path / "status.json", {"status": "error", "message": str(error)})
    finally:
        with LOCK:
            PENDING.discard(path.name)


def start(request):
    if not isinstance(request, dict):
        raise ValueError("Expected a JSON object.")
    action = request.get("action")
    if action == "dock":
        candidates = request.get("candidates")
        receptors = request.get("receptors")
        method = request.get("method")
        if not isinstance(candidates, list) or not 1 <= len(candidates) <= 2:
            raise ValueError("Enter one or two ligand SMILES.")
        if any(not isinstance(s, str) or not 1 <= len(s.strip()) <= 2000
               or any(c.isspace() for c in s.strip()) for s in candidates):
            raise ValueError("Enter a single SMILES in each candidate field.")
        if not isinstance(receptors, list) or not receptors or any(pdb not in RECEPTORS for pdb in receptors):
            raise ValueError("Choose one or more known CDK2 receptors.")
        if method not in ("both", "pocket", "template"):
            raise ValueError("Choose a docking approach.")
        payload = {"action": action, "candidates": [s.strip() for s in candidates],
                   "receptors": list(dict.fromkeys(receptors)), "method": method}
    elif action == "prepare":
        pose = request.get("pose")
        if not isinstance(pose, str) or not POSE.fullmatch(pose):
            raise ValueError("Select a completed docking pose.")
        job = request.get("job")
        if not isinstance(job, str) or status(job).get("status") != "done":
            raise ValueError("Select a completed docking job.")
        source = artifact(job, pose, "ligand.sdf").parent
        charge_method = request.get("charge_method", "bcc")
        if charge_method not in ("bcc", "gas"):
            raise ValueError("Choose AM1-BCC or Gasteiger charge assignment.")
        payload = {"action": action, "source": str(source), "pose": pose, "charge_method": charge_method}
    else:
        raise ValueError("Unknown docking action.")
    with LOCK:
        if len(PENDING) >= 2:
            raise ValueError("Two docking jobs are queued. Wait for one to finish.")
        ROOT.mkdir(parents=True, exist_ok=True)
        # Keep recent jobs available while bounding storage on a local workstation.
        cutoff = time.time() - 3 * 24 * 3600
        for old in ROOT.iterdir():
            if TOKEN.fullmatch(old.name) and old.is_dir() and old.name not in PENDING and old.stat().st_mtime < cutoff:
                shutil.rmtree(old)
        job = uuid.uuid4().hex
        path = ROOT / job
        path.mkdir()
        write_json(path / "status.json", {"status": "running", "message": "Queued for docking or parameterization…"})
        PENDING.add(job)
        POOL.submit(_execute, path, payload)
    return job
