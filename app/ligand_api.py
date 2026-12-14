"""Standard-library bridge between the web app and the ligand tool environments."""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

APP = Path(__file__).resolve().parent
ROOT = APP.parent


def python_for(env, override):
    if os.environ.get(override):
        return os.environ[override]
    if env == "cdk2-prep":
        # RDKit and Dimorphite-DL come with the app's own environment.
        import runtime
        return runtime.require()
    prefixes = [Path(sys.prefix).parent]
    if os.environ.get("CONDA_EXE"):
        prefixes.insert(0, Path(os.environ["CONDA_EXE"]).resolve().parent.parent / "envs")
    prefixes += [Path.home() / ".conda/envs", Path("/opt/anaconda3/envs")]
    for base in prefixes:
        candidate = base / env / "bin/python"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"Set {override} to the Python executable in {env}.")


def catalog():
    task = (ROOT / "challenge-tasks/CDK2-with-ligands.txt").read_text().splitlines()
    start = task.index("Ligands:") + 1
    inputs = {f"L{i}": line for i, line in enumerate(task[start:start + 4], 1)}
    with (ROOT / "docs/cdk2-ligand-prep/imidazole_states.tsv").open() as handle:
        rows = {(row["ligand"], row["state_id"]): row
                for row in csv.DictReader(handle, delimiter="\t")}
    options = []
    definitions = {
        "L1": [("input", "Input neutral", None)],
        "L2": [("input", "Input neutral", None)],
        "L3": [("A", "A · Input neutral", None), ("C", "C · Imidazolate (−1)", "C")],
        "L4": [("A", "A · Input neutral", None), ("B", "B · Alternate neutral tautomer", "B"),
               ("C", "C · Imidazolate (−1)", "C")],
    }
    for ligand, states in definitions.items():
        for key, label, row_key in states:
            smiles = rows[(ligand, row_key)]["canonical_isomeric_smiles"] if row_key else inputs[ligand]
            options.append({"id": f"{ligand}-{key}", "ligand": ligand, "label": label,
                            "smiles": smiles, "neutral": row_key != "C"})
    return options


def run(request):
    if not isinstance(request, dict):
        raise ValueError("Expected a JSON object.")
    action = request.get("action")
    smiles = request.get("smiles")
    # Existing callers can still send a catalog id. The current UI always sends SMILES.
    if smiles is None and action == "predict" and request.get("state"):
        smiles = next((item["smiles"] for item in catalog() if item["id"] == request["state"]), None)
    if not isinstance(smiles, str) or not 1 <= len(smiles.strip()) <= 2000:
        raise ValueError("Enter a SMILES string of 1 to 2000 characters.")
    smiles = smiles.strip()
    if any(char.isspace() for char in smiles):
        raise ValueError("Enter one SMILES string, without a name or internal whitespace.")
    if action == "predict":
        method = request.get("method")
        if method not in ("dimorphite", "qupkake"):
            raise ValueError("Choose a prediction method.")
        payload = {"action": action, "method": method, "smiles": smiles}
        if method == "dimorphite":
            low, high = float(request.get("low", 7.4)), float(request.get("high", 7.4))
            if not 0 <= low <= high <= 14:
                raise ValueError("Choose a pH interval between 0 and 14.")
            payload.update(low=low, high=high)
    elif action == "preview":
        forcefield = request.get("forcefield")
        site = request.get("site")
        if forcefield not in ("none", "MMFF94", "MMFF94s", "UFF"):
            raise ValueError("Choose a supported geometry force field.")
        if site is not None and (type(site) is not int or site < 0):
            raise ValueError("Invalid atom index.")
        payload = {"action": action, "smiles": smiles, "forcefield": forcefield, "site": site}
    else:
        raise ValueError("Unknown ligand action.")
    qupkake = payload.get("method") == "qupkake"
    python = (python_for("cdk2-qupkake", "QUPKAKE_PYTHON") if qupkake
              else python_for("cdk2-prep", "LIGAND_PYTHON"))
    try:
        result = subprocess.run([python, "-B", str(APP / "ligand_worker.py")],
                                input=json.dumps(payload), capture_output=True, text=True,
                                timeout=180)
    except FileNotFoundError as error:
        raise RuntimeError(f"Ligand Python executable not found: {python}") from error
    if result.returncode:
        last = (result.stderr.strip() or result.stdout.strip()).splitlines()
        raise RuntimeError(last[-1] if last else "The ligand worker did not return results.")
    response = json.loads(result.stdout)
    if "input_error" in response:
        raise ValueError(response["input_error"])
    return response
