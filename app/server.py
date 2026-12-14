"""Starter web app: enter a PDB ID, see the structure in 3D.

Run from the repo root:  python3 app/server.py   (then open http://localhost:8000)

Standard library only. The browser page (app/static/) asks this server for
/api/structure/<PDB ID>; the server downloads the structure from the RCSB and
returns it as JSON. Put your own processing (cleanup, ligand placement,
system setup...) in load_structure() or in new /api/ routes.
"""

import json
import os
import re
import shutil
import ssl
import subprocess
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ligand_api

STATIC_DIR = Path(__file__).resolve().parent / "static"
PORT = int(os.environ.get("PORT", "8000"))
PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
WORKER = Path(__file__).resolve().parent / "protonate.py"
MAX_BODY = 4 * 1024 * 1024


def pka_python():
    """The interpreter that has propka and pdb2pqr installed.

    They don't run on every Python (propka 3.5.1 breaks on 3.14), so this looks
    for one that does instead of using the server's own. Set PKA_PYTHON to point
    it somewhere else.
    """
    chosen = os.environ.get("PKA_PYTHON")
    if chosen:
        return chosen
    candidates = [Path.home() / "miniforge3/envs/pka/bin/python",
                  Path.home() / "miniconda3/envs/pka/bin/python"]
    for path in candidates:
        if path.exists():
            return str(path)
    return shutil.which("python3") or "python3"


def protonate(request):
    """Run the protonation worker. Raises LookupError/RuntimeError with a message."""
    engine = request.get("engine", "propka")
    if engine != "propka":
        raise LookupError(f"The {engine} engine isn't wired up yet.")

    structure = load_structure(request["id"])
    if structure["format"] != "pdb":
        raise RuntimeError(f"{structure['id']} has no PDB file; PROPKA needs one.")
    request = dict(request, pdb=structure["data"])

    run = subprocess.run(
        [pka_python(), "-I", str(WORKER)],
        input=json.dumps(request), capture_output=True, text=True, timeout=300,
    )
    if run.returncode != 0:
        tail = (run.stderr or "").strip().splitlines()
        raise RuntimeError(tail[-1] if tail else f"the worker exited {run.returncode}")
    result = json.loads(run.stdout)
    result["id"] = structure["id"]
    return result


def fetch(url, timeout=30):
    """GET a URL as text. Raises urllib.error.HTTPError for HTTP errors (e.g. 404)."""
    req = urllib.request.Request(url, headers={"User-Agent": "hackathon-starter-app"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.URLError as err:
        # Some Python installs (conda, python.org) can't verify some servers'
        # certificates; curl uses the system's certificates and usually can.
        if isinstance(err, urllib.error.HTTPError) or not isinstance(err.reason, ssl.SSLError):
            raise
        return fetch_with_curl(url, timeout)


def fetch_with_curl(url, timeout):
    run = subprocess.run(
        ["curl", "-sSL", "--max-time", str(timeout), "-w", "\n%{http_code}", url],
        capture_output=True, text=True,
    )
    if run.returncode != 0:
        raise OSError(run.stderr.strip() or f"curl exited {run.returncode}")
    body, _, code = run.stdout.rpartition("\n")
    if code != "200":
        raise urllib.error.HTTPError(url, int(code), f"HTTP {code}", None, None)
    return body


def load_structure(pdb_id):
    """Return {"id", "title", "format", "data"} for a PDB ID, or raise LookupError."""
    pdb_id = pdb_id.upper()
    # Large entries have no .pdb file, only mmCIF.
    for fmt, ext in (("pdb", "pdb"), ("cif", "cif")):
        try:
            data = fetch(f"https://files.rcsb.org/download/{pdb_id}.{ext}")
            break
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
    else:
        raise LookupError(f"No structure found for {pdb_id}")

    title = ""
    try:
        entry = json.loads(fetch(f"https://data.rcsb.org/rest/v1/core/entry/{pdb_id}", timeout=10))
        title = entry.get("struct", {}).get("title", "")
    except Exception:
        pass  # The title is nice to have; the structure is what matters.

    return {"id": pdb_id, "title": title, "format": fmt, "data": data}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_GET(self):
        if self.path.startswith("/api/structure/"):
            return self.structure(self.path.rsplit("/", 1)[-1])
        if self.path == "/api/ligands":
            return self.send_json(200, ligand_api.catalog())
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/protonate":
            return self.protonation()
        if self.path == "/api/ligands":
            return self.ligand()
        return self.send_json(404, {"error": f"No route {self.path}"})

    def ligand(self):
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Use application/json for ligand requests."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.send_json(400, {"error": "Invalid ligand request size."})
            payload = json.loads(self.rfile.read(length))
            return self.send_json(200, ligand_api.run(payload))
        except (TypeError, ValueError) as error:
            return self.send_json(400, {"error": str(error)})
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "The ligand tool timed out."})
        except RuntimeError as error:
            return self.send_json(503, {"error": str(error)})

    def protonation(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.send_json(413, {"error": "Request too large"})
        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send_json(400, {"error": "Body is not JSON"})
        if not PDB_ID.match(str(request.get("id", ""))):
            return self.send_json(400, {"error": "Load a structure first"})
        try:
            return self.send_json(200, protonate(request))
        except LookupError as err:
            return self.send_json(501, {"error": str(err)})
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "Protonation timed out after 5 minutes"})
        except Exception as err:
            return self.send_json(500, {"error": f"Protonation failed: {err}"})

    def structure(self, pdb_id):
        if not PDB_ID.match(pdb_id):
            return self.send_json(400, {"error": f"'{pdb_id}' is not a PDB ID (a digit and 3 letters or digits, e.g. 1UBQ)"})
        try:
            return self.send_json(200, load_structure(pdb_id))
        except LookupError as err:
            return self.send_json(404, {"error": str(err)})
        except Exception as err:
            return self.send_json(502, {"error": f"Could not download {pdb_id.upper()}: {err}"})

    def send_json(self, status, body):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Serving on http://localhost:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
