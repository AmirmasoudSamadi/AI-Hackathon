"""RDKit previews and local small-molecule protonation predictions."""
import base64
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from rdkit import Chem
from rdkit.Chem import AllChem, rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D


def molecule(smiles):
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or mol.GetNumAtoms() > 100:
        raise ValueError("The ligand could not be parsed or exceeds 100 atoms.")
    return mol


def preview(payload):
    mol = molecule(payload["smiles"])
    site = payload["site"]
    rdDepictor.Compute2DCoords(mol)
    draw = rdMolDraw2D.MolDraw2DCairo(620, 380)
    draw.drawOptions().clearBackground = False
    draw.DrawMolecule(mol, highlightAtoms=[site] if site is not None and site < mol.GetNumAtoms() else [])
    draw.FinishDrawing()
    result = {"image": base64.b64encode(draw.GetDrawingText()).decode("ascii"),
              "charge": Chem.GetFormalCharge(mol), "sdf": None, "geometry": ""}
    posed = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = 2026
    if AllChem.EmbedMolecule(posed, params) != 0:
        result["geometry"] = "3D embedding did not converge. The 2D view is available."
        return result
    ff = payload["forcefield"]
    if ff in ("MMFF94", "MMFF94s") and AllChem.MMFFHasAllMoleculeParams(posed):
        status = AllChem.MMFFOptimizeMolecule(posed, mmffVariant=ff, maxIters=500)
    elif ff == "UFF" and AllChem.UFFHasAllMoleculeParams(posed):
        status = AllChem.UFFOptimizeMolecule(posed, maxIters=500)
    elif ff == "none":
        status = 0
    else:
        status = -1
    result["geometry"] = {
        -1: f"{ff} parameters are unavailable. Showing the initial ETKDG conformer.",
        0: "ETKDG conformer." if ff == "none" else f"ETKDG conformer relaxed with {ff}.",
        1: f"{ff} reached its iteration limit. Showing the last geometry.",
    }[status]
    result["sdf"] = Chem.MolToMolBlock(posed) + "$$$$\n"
    return result


def dimorphite(payload):
    from dimorphite_dl import protonate_smiles
    items = protonate_smiles(payload["smiles"], ph_min=payload["low"], ph_max=payload["high"],
                            max_variants=128)
    variants = {}
    for smiles in items:
        mol = molecule(smiles)
        variants[Chem.MolToSmiles(mol)] = Chem.GetFormalCharge(mol)
    return {"variants": [{"smiles": key, "charge": variants[key]}
                         for key in sorted(variants, key=lambda key: (abs(variants[key]), key))]}


def qupkake(payload):
    parent = molecule(payload["smiles"])
    xtb = os.environ.get("XTBPATH")
    if not xtb or not os.access(xtb, os.X_OK):
        raise ValueError("Set XTBPATH to the executable xTB 6.4.1 build before running QupKake.")
    executable = Path(sys.executable).with_name("qupkake")
    if not executable.is_file():
        raise ValueError("Install QupKake in the QUPKAKE_PYTHON environment.")
    with TemporaryDirectory(prefix="ligand-qupkake-") as directory:
        command = [str(executable), "smiles", payload["smiles"], "-r", "run", "-o", "sites.sdf"]
        run = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=150)
        output = Path(directory) / "run/output/sites.sdf"
        if run.returncode or not output.is_file():
            log = Path(directory) / "run/logs/error_log.txt"
            detail = log.read_text() if log.exists() and log.stat().st_size else run.stderr or run.stdout
            lines = detail.strip().splitlines()
            raise ValueError("QupKake produced no SDF. " + (lines[-1][:400] if lines else ""))
        canonical = Chem.MolToSmiles(parent)
        reference = {rank: idx for idx, rank in enumerate(Chem.CanonicalRankAtoms(parent))}
        sites = []
        for record in Chem.SDMolSupplier(str(output)):
            if record is None or Chem.MolToSmiles(record) != canonical:
                raise ValueError("Could not map the QupKake output onto the starting ligand.")
            idx = int(record.GetProp("idx"))
            site = reference[Chem.CanonicalRankAtoms(record)[idx]]
            pka = float(record.GetProp("pka"))
            if math.isfinite(pka):
                sites.append({"site": site, "element": parent.GetAtomWithIdx(site).GetSymbol(),
                              "type": record.GetProp("pka_type"), "pka": pka})
        return {"sites": sorted(sites, key=lambda row: (row["site"], row["type"]))}


def main():
    payload = json.load(sys.stdin)
    if payload["action"] == "preview":
        result = preview(payload)
    elif payload["method"] == "dimorphite":
        result = dimorphite(payload)
    else:
        result = qupkake(payload)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(str(error))
