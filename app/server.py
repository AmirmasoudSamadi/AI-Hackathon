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
import sys
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ligand_api
import docking_api
import runtime

STATIC_DIR = Path(__file__).resolve().parent / "static"
PORT = int(os.environ.get("PORT", "8000"))
PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
WORKER = Path(__file__).resolve().parent / "protonate.py"
MAX_BODY = 4 * 1024 * 1024
MAX_DETAIL = 20000


def pka_python():
    """The Python with propka, pdb2pqr and numpy: the app's own environment
    (app/runtime.py builds it). Set PKA_PYTHON to use another one."""
    return os.environ.get("PKA_PYTHON") or runtime.require()


def working_structure(request):
    """The structure a stage should run on: the one passed in, else the entry."""
    if request.get("pdb"):
        return {"id": request["id"].upper(), "format": "pdb", "data": request["pdb"]}
    return load_structure(request["id"])


def clean_up(request):
    structure = working_structure(request)
    if structure["format"] != "pdb":
        raise RuntimeError(f"{structure['id']} has no PDB file; this stage needs one.")
    job = dict(request, pdb=structure["data"])
    result = run_worker(sys.executable, CLEANUP_WORKER, job)
    result["id"] = structure["id"]
    return result


def protonate(request):
    """Run the protonation worker. Raises LookupError/RuntimeError with a message."""
    engine = request.get("engine", "propka")
    if engine != "propka":
        raise LookupError(f"The {engine} engine isn't wired up yet.")

    structure = working_structure(request)
    if structure["format"] != "pdb":
        raise RuntimeError(f"{structure['id']} has no PDB file; PROPKA needs one.")
    result = run_worker(pka_python(), WORKER, dict(request, pdb=structure["data"]))
    result["id"] = structure["id"]
    return result


class WorkerError(RuntimeError):
    """A worker failed. `detail` keeps everything it printed, not just the summary.

    Engines like Spruce explain themselves over many lines (licence checks,
    per-residue warnings, the traceback); the last line alone is rarely the
    reason, so the whole thing goes to the page.
    """

    def __init__(self, summary, detail=""):
        super().__init__(summary)
        self.detail = detail[:MAX_DETAIL]


def run_worker(python, script, request, env=None, timeout=300):
    """Run a JSON-in/JSON-out worker script. Raises WorkerError with its output."""
    run = subprocess.run(
        [python, "-I", str(script)],
        input=json.dumps(request), capture_output=True, text=True, timeout=timeout,
        env=env,
    )
    if run.returncode != 0:
        stderr = (run.stderr or "").strip()
        tail = stderr.splitlines()
        raise WorkerError(tail[-1] if tail else f"the worker exited {run.returncode}", stderr)
    return json.loads(run.stdout)


# --- Sidechains & loops (stage 2) -------------------------------------------
# All engines run in the app's own environment; override with OE_PYTHON / PM3_PYTHON.

SIDECHAIN_WORKER = Path(__file__).resolve().parent / "sidechains.py"
CLEANUP_WORKER = Path(__file__).resolve().parent / "cleanup.py"


def env_python(variable):
    """The app's own environment has every engine; VARIABLE overrides it."""
    return os.environ.get(variable) or runtime.require()


def oe_license(path=None):
    """The OpenEye license file: the one the user pointed to, else OE_LICENSE, else ~/oe_license.txt."""
    for candidate in (path, os.environ.get("OE_LICENSE"), str(Path.home() / "oe_license.txt")):
        if candidate and Path(candidate).expanduser().is_file():
            return str(Path(candidate).expanduser())
    return None


def pick_folder(prompt):
    """Open the OS's own folder picker on this machine; the chosen path, or None if cancelled.

    A web page can't see real paths on disk, but this server runs locally, so it
    can show the native dialog itself.
    """
    if sys.platform == "darwin":
        script = f'POSIX path of (choose folder with prompt "{prompt}")'
        run = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        if run.returncode != 0:
            if "-128" in run.stderr:  # the user pressed Cancel
                return None
            raise RuntimeError(run.stderr.strip() or "the folder picker failed")
        return run.stdout.strip().rstrip("/") or "/"
    zenity = shutil.which("zenity")
    if zenity:
        run = subprocess.run([zenity, "--file-selection", "--directory", f"--title={prompt}"],
                             capture_output=True, text=True, timeout=600)
        return run.stdout.strip() or None
    raise LookupError("No folder picker on this system: type the path instead.")


def scan_openeye_folder(folder, max_depth=3, max_entries=20000):
    """Look in a folder (and a few levels below) for an OpenEye license and a Spruce loop database."""
    found = {"license": None, "loopDb": None}
    root = Path(folder)
    seen = 0
    for path, dirs, files in os.walk(root):
        depth = len(Path(path).relative_to(root).parts)
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")] if depth < max_depth else []
        for name in sorted(files):
            lower = name.lower()
            if not found["license"] and lower.endswith(".txt") and "license" in lower:
                found["license"] = str(Path(path) / name)
            if not found["loopDb"] and lower.endswith(".loop_db"):
                found["loopDb"] = str(Path(path) / name)
        seen += len(files) + len(dirs)
        if all(found.values()) or seen > max_entries:
            break
    return found


def engines():
    # Everything comes with the app's environment: "installed" stays true while
    # it builds, and running an engine early says to wait.
    return {
        "spruce": {"installed": True, "license": oe_license()},
        "promod3": {"installed": True},
        "alphafold": {"installed": True},
        "tools": runtime.status(),
    }


def alphafold_models(pdb_id):
    """{chain: {"pdb": AlphaFold DB model}} via the PDBe SIFTS chain -> UniProt mapping."""
    mapping = json.loads(fetch(f"https://www.ebi.ac.uk/pdbe/api/mappings/uniprot/{pdb_id.lower()}"))
    best = {}  # chain -> (covered length, accession); fusions map one chain to several
    for accession, info in mapping.get(pdb_id.lower(), {}).get("UniProt", {}).items():
        for m in info.get("mappings", []):
            length = m["unp_end"] - m["unp_start"]
            if length > best.get(m["chain_id"], (0, None))[0]:
                best[m["chain_id"]] = (length, accession)
    models, cache = {}, {}
    for chain, (_, accession) in best.items():
        if accession not in cache:
            try:
                entry = json.loads(fetch(f"https://alphafold.ebi.ac.uk/api/prediction/{accession}"))[0]
                cache[accession] = fetch(entry["pdbUrl"], timeout=60)
            except Exception:
                cache[accession] = None  # no prediction for this protein
        if cache[accession]:
            models[chain] = {"pdb": cache[accession]}
    return models


def build_sidechains(request):
    engine = request.get("engine", "spruce")
    structure = working_structure(request)
    if structure["format"] != "pdb":
        raise RuntimeError(f"{structure['id']} has no PDB file; this stage needs one.")
    job = {"engine": engine, "pdb": structure["data"], "loops": bool(request.get("loops", True))}
    env = None

    if engine == "spruce":
        python = env_python("OE_PYTHON")
        license_path = oe_license(request.get("licensePath"))
        if not license_path:
            raise LookupError("No OpenEye license file found. Point to oe_license.txt under Spruce options.")
        env = dict(os.environ, OE_LICENSE=license_path)
        job["loopDb"] = request.get("loopDb") or ""
    elif engine == "promod3":
        python = env_python("PM3_PYTHON")
    elif engine == "alphafold":
        python = pka_python()
        job["alphafold"] = alphafold_models(structure["id"])
        if not job["alphafold"]:
            raise LookupError(f"No AlphaFold DB model found for the proteins in {structure['id']}.")
    else:
        raise LookupError(f"Unknown engine {engine}")

    result = run_worker(python, SIDECHAIN_WORKER, job, env=env, timeout=600)
    result["id"] = structure["id"]

    # Hydrogens: re-run stage 1 on the completed model with the same settings,
    # so states and the pKa table reflect the residues that were just built.
    settings = request.get("protonation") or {}
    try:
        protonated = run_worker(pka_python(), WORKER, dict(settings, pdb=result["structure"]))
        protonated["id"] = structure["id"]
        result["protonation"] = protonated
    except Exception as err:
        result["notes"].append(f"Couldn't re-protonate the rebuilt model ({err}); it has no hydrogens.")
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
        if self.path == "/api/engines":
            return self.send_json(200, engines())
        if self.path == "/api/runtime":
            return self.send_json(200, runtime.status())
        if self.path == "/api/ligands":
            return self.send_json(200, ligand_api.catalog())
        if self.path.startswith("/api/docking/"):
            return self.docking_result()
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/protonate":
            return self.protonation()
        if self.path == "/api/sidechains":
            return self.sidechains()
        if self.path == "/api/cleanup":
            return self.cleanup()
        if self.path == "/api/pick-folder":
            return self.pick_openeye_folder()
        if self.path == "/api/ligands":
            return self.ligand()
        if self.path == "/api/docking":
            return self.docking_start()
        return self.send_json(404, {"error": f"No route {self.path}"})

    def pick_openeye_folder(self):
        # JSON only: other sites can't send that cross-origin without a
        # preflight this server never answers, so they can't pop the dialog.
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.send_json(415, {"error": "Send JSON"})
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            folder = pick_folder("Choose the folder with your OpenEye license (and Spruce loop database)")
        except LookupError as err:
            return self.send_json(501, {"error": str(err)})
        except Exception as err:
            return self.send_json(500, {"error": f"Folder picker failed: {err}"})
        if folder is None:
            return self.send_json(200, {"cancelled": True})
        return self.send_json(200, {"folder": folder, **scan_openeye_folder(folder)})

    def cleanup(self):
        request = self.read_request()
        if request is None:
            return
        try:
            return self.send_json(200, clean_up(request))
        except WorkerError as err:
            return self.send_json(500, {"error": f"Cleanup failed: {err}", "detail": err.detail})
        except Exception as err:
            return self.send_json(500, {"error": f"Cleanup failed: {err}"})

    def read_request(self):
        """Parsed JSON body, or None after sending the error itself."""
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self.send_json(413, {"error": "Request too large"})
            return None
        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self.send_json(400, {"error": "Body is not JSON"})
            return None
        if not PDB_ID.match(str(request.get("id", ""))):
            self.send_json(400, {"error": "Load a structure first"})
            return None
        return request

    def sidechains(self):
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
            return self.send_json(200, build_sidechains(request))
        except LookupError as err:
            return self.send_json(501, {"error": str(err)})
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "Rebuilding timed out after 10 minutes"})
        except WorkerError as err:
            return self.send_json(500, {"error": f"Rebuilding failed: {err}", "detail": err.detail})
        except Exception as err:
            return self.send_json(500, {"error": f"Rebuilding failed: {err}"})

    def docking_start(self):
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Use application/json for docking requests."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16000:
                raise ValueError("Invalid docking request size.")
            job = docking_api.start(json.loads(self.rfile.read(length)))
            return self.send_json(202, {"job": job})
        except (TypeError, ValueError) as error:
            return self.send_json(400, {"error": str(error)})

    def docking_result(self):
        parts = self.path.removeprefix("/api/docking/").split("/")
        try:
            if len(parts) == 1:
                return self.send_json(200, docking_api.status(parts[0]))
            if len(parts) != 3:
                raise ValueError("Unknown docking file.")
            file = docking_api.artifact(*parts)
            with file.open("rb") as handle:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(file.stat().st_size))
                self.send_header("Content-Disposition", f'attachment; filename="{file.name}"')
                self.end_headers()
                shutil.copyfileobj(handle, self.wfile)
        except (ValueError, FileNotFoundError) as error:
            return self.send_json(404, {"error": str(error)})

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
        except WorkerError as err:
            return self.send_json(500, {"error": f"Protonation failed: {err}", "detail": err.detail})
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
    runtime.ensure_started()  # first run: builds app/.runtime/env in the background
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Serving on http://localhost:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
