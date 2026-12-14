"""Pocket docking, reference-guided refinement, and pose exports."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, rdFMCS, rdMolAlign
from scipy.spatial.distance import cdist

from docking_api import write_json

REFERENCES = {"9GNO": "A1INI", "9GOP": "A1IOI", "9GP3": "A1IOP"}
SEED = 2026


def progress(path, message):
    write_json(path / "status.json", {"status": "running", "message": message})


def executable(name):
    configured = os.environ.get(name.upper() + "_BIN")
    nearby = Path(sys.executable).with_name(name)
    path = configured or (str(nearby) if nearby.is_file() else shutil.which(name))
    if not path:
        raise RuntimeError(f"Install {name} or set {name.upper()}_BIN.")
    return path


def command(name, args, cwd, timeout=180, log=None):
    env = dict(os.environ)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    answer = subprocess.run([executable(name), *map(str, args)], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=timeout)
    combined = answer.stdout + answer.stderr
    if log:
        Path(log).write_text(combined)
    if answer.returncode:
        lines = [line.strip() for line in combined.splitlines() if line.strip()]
        tail = " | ".join(lines[-3:])[-500:]
        raise RuntimeError(f"{name} failed ({answer.returncode}): {tail}")
    return combined


def retrieve(destination, url):
    if not destination.is_file():
        tmp = destination.with_suffix(".download")
        command("curl", ["-fsSL", "--max-time", "45", "--output", tmp, url], destination.parent)
        tmp.replace(destination)


def receptor_data(pdb, cache):
    from openmm.app import PDBFile
    from pdbfixer import PDBFixer

    cache.mkdir(parents=True, exist_ok=True)
    ccd = REFERENCES[pdb]
    cif = cache / f"{pdb}.cif"
    ligand_file = cache / f"{pdb}.sdf"
    protein = cache / f"{pdb}-protein.pdb"
    pdbqt = cache / f"{pdb}-protein.pdbqt"
    retrieve(cif, f"https://files.rcsb.org/download/{pdb}.cif")
    retrieve(ligand_file, f"https://models.rcsb.org/v1/{pdb}/ligand?label_comp_id={ccd}&encoding=sdf")
    ref = next((m for m in Chem.SDMolSupplier(str(ligand_file)) if m is not None), None)
    if ref is None or not ref.GetNumConformers() or ref.GetProp("_Name").strip() != ccd:
        raise RuntimeError(f"Could not read the expected {ccd} co-crystal coordinates.")
    if not protein.is_file():
        fixer = PDBFixer(filename=str(cif))
        fixer.removeHeterogens(keepWater=False)
        fixer.findMissingResidues()
        # Do not invent unresolved loops in the docking receptor.
        fixer.missingResidues = {}
        fixer.findNonstandardResidues()
        fixer.replaceNonstandardResidues()
        fixer.findMissingAtoms()
        fixer.addMissingAtoms(seed=SEED)
        fixer.addMissingHydrogens(7.4)
        tmp = protein.with_suffix(".new")
        with tmp.open("w") as stream:
            PDBFile.writeFile(fixer.topology, fixer.positions, stream, keepIds=True)
        tmp.replace(protein)
    if not pdbqt.is_file():
        tmp = pdbqt.with_suffix(".new.pdbqt")
        command("obabel", ["-ipdb", protein, "-opdbqt", "-O", tmp, "-xr"], cache)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise RuntimeError("Open Babel could not prepare a rigid receptor PDBQT.")
        tmp.replace(pdbqt)
    atom_lines = [line for line in protein.read_text().splitlines()
                  if line.startswith("ATOM  ") and line[76:78].strip() not in ("H", "D")]
    coords = np.array([[float(line[axis:axis + 8]) for axis in (30, 38, 46)] for line in atom_lines])
    refcoords = ref.GetConformer().GetPositions()
    center = (refcoords.min(axis=0) + refcoords.max(axis=0)) / 2
    size = np.maximum(20.0, refcoords.max(axis=0) - refcoords.min(axis=0) + 12)
    return {"ref": ref, "protein": protein, "pdbqt": pdbqt, "coords": coords,
            "center": center, "size": size}


def heavy_molecule(smiles):
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or not 2 <= mol.GetNumHeavyAtoms() <= 100 or len(Chem.GetMolFrags(mol)) != 1:
        raise ValueError("Dock one connected ligand at a time (2–100 heavy atoms). Remove counterions.")
    return mol


def conformer(mol):
    result = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = SEED
    if AllChem.EmbedMolecule(result, params) != 0:
        raise ValueError("Could not generate a 3D conformer for this ligand.")
    if AllChem.MMFFHasAllMoleculeParams(result):
        AllChem.MMFFOptimizeMolecule(result, maxIters=500)
    elif AllChem.UFFHasAllMoleculeParams(result):
        AllChem.UFFOptimizeMolecule(result, maxIters=500)
    return result


def common_core(mol, reference):
    result = rdFMCS.FindMCS([mol, reference], timeout=5, ringMatchesRingOnly=True,
                           completeRingsOnly=True, bondCompare=rdFMCS.BondCompare.CompareOrderExact)
    if result.numAtoms < 3:
        return None
    return Chem.MolFromSmarts(result.smartsString)


def guided_seed(start, ref, core):
    if core is None or core.GetNumAtoms() < 6 or core.GetNumAtoms() / start.GetNumHeavyAtoms() < 0.35:
        raise ValueError("Shared scaffold too small for a meaningful template placement.")
    seed = Chem.Mol(start)
    rmsd, transform, mapping = rdMolAlign.GetBestAlignmentTransform(
        seed, ref, map=[list(zip(a, b)) for a in seed.GetSubstructMatches(core, maxMatches=8)
                        for b in ref.GetSubstructMatches(core, maxMatches=8)])
    from rdkit.Chem import rdMolTransforms
    rdMolTransforms.TransformConformer(seed.GetConformer(), transform)
    return seed


def ligand_pdbqt(mol, path):
    from meeko import MoleculePreparation, PDBQTWriterLegacy
    setup, = MoleculePreparation().prepare(mol)
    text, ok, error = PDBQTWriterLegacy.write_string(setup)
    if not ok:
        raise RuntimeError(f"Meeko could not write the ligand PDBQT: {error}")
    path.write_text(text)


def read_poses(path, original):
    from meeko import PDBQTMolecule, RDKitMolCreate
    results = RDKitMolCreate.from_pdbqt_mol(PDBQTMolecule.from_file(str(path), skip_typing=True))
    mol, = results
    if mol is None or Chem.MolToSmiles(Chem.RemoveHs(mol)) != Chem.MolToSmiles(original):
        raise RuntimeError("Docking output did not preserve the input ligand structure, stereo and charge.")
    return mol


def vina_pose(start, original, receptor, folder, method):
    box = [str(value) for value in (*receptor["center"], *receptor["size"])]
    ligand_pdbqt(start, folder / "input.pdbqt")
    options = ["--receptor", receptor["pdbqt"], "--ligand", "input.pdbqt",
               "--center_x", box[0], "--center_y", box[1], "--center_z", box[2],
               "--size_x", box[3], "--size_y", box[4], "--size_z", box[5],
               "--cpu", "2", "--seed", str(SEED), "--exhaustiveness", "8",
               "--num_modes", "5", "--out", "poses.pdbqt"]
    if method == "template":
        options.append("--local_only")
    stdout = command("vina", options, folder, timeout=240, log=folder / "vina.log")
    pose_file = folder / "poses.pdbqt"
    if not pose_file.is_file():
        raise RuntimeError("Vina did not produce pose coordinates.")
    mol = read_poses(pose_file, original)
    scores = [float(score) for score in re.findall(r"REMARK VINA RESULT:\s+(-?\d+(?:\.\d+)?)", pose_file.read_text())]
    if not scores:
        score = re.search(r"(?:Estimated Free Energy of Binding|Affinity)\s*:\s*(-?\d+(?:\.\d+)?)", stdout)
        if score:
            scores = [float(score.group(1))]
    return mol, scores


def reference_rmsd(mol, ref, core, conf_id):
    if core is None:
        return None
    coords = mol.GetConformer(conf_id).GetPositions()
    refcoords = ref.GetConformer().GetPositions()
    pairs = [(a, b) for a in mol.GetSubstructMatches(core, maxMatches=8)
             for b in ref.GetSubstructMatches(core, maxMatches=8)]
    return round(min(float(np.sqrt(np.mean(np.sum((coords[list(a)] - refcoords[list(b)]) ** 2, axis=1))))
                     for a, b in pairs), 2) if pairs else None


def quality(mol, conf_id, receptor, core, score):
    atom_ids = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() > 1]
    coords = mol.GetConformer(conf_id).GetPositions()[atom_ids]
    distances = cdist(coords, receptor["coords"])
    return {"score": score, "clashes": int(np.sum(distances < 2.0)),
            "contacts": int(np.sum(distances.min(axis=1) < 4.0)),
            "core_atoms": core.GetNumAtoms() if core else 0,
            "core_fraction": (core.GetNumAtoms() / len(atom_ids)) if core else 0.0,
            "core_rmsd": reference_rmsd(mol, receptor["ref"], core, conf_id)}


def supported(item):
    return item["core_fraction"] >= 0.65 and item["core_rmsd"] is not None and item["core_rmsd"] <= 2.5


def ordering(item):
    # A close, conserved scaffold is stronger structural evidence than a better Vina score.
    return (item["clashes"], not supported(item),
            item["score"] if item["score"] is not None else float("inf"),
            item["core_rmsd"] if item["core_rmsd"] is not None else float("inf"), -item["contacts"])


def write_pose(mol, conf_id, receptor, folder, metrics):
    mol.SetProp("_Name", "LIG")
    with Chem.SDWriter(str(folder / "ligand.sdf")) as writer:
        writer.write(mol, confId=conf_id)
    with Chem.SDWriter(str(folder / "reference.sdf")) as writer:
        writer.write(receptor["ref"])
    protein = receptor["protein"].read_text()
    (folder / "receptor.pdb").write_text(protein)
    ligand_block = Chem.MolToPDBBlock(mol, confId=conf_id)
    (folder / "ligand.pdb").write_text(ligand_block)
    offset = max(int(line[6:11]) for line in protein.splitlines() if line.startswith(("ATOM  ", "TER   ")))
    ligand_lines = []
    for line in ligand_block.splitlines():
        if line.startswith(("ATOM  ", "HETATM")):
            serial = offset + int(line[6:11])
            ligand_lines.append(f"HETATM{serial:5d}" + line[11:17] + "LIG Z   1" + line[26:])
        elif line.startswith("CONECT"):
            numbers = [int(line[index:index + 5]) + offset for index in range(6, len(line), 5)]
            ligand_lines.append("CONECT" + "".join(f"{number:5d}" for number in numbers))
    receptor_lines = [line for line in protein.splitlines() if line[:6].strip() not in ("END", "CONECT")]
    (folder / "complex.pdb").write_text("\n".join(receptor_lines + ligand_lines + ["END"]) + "\n")
    command("obabel", ["-isdf", "ligand.sdf", "-omol2", "-O", "ligand.mol2"], folder)
    if not (folder / "ligand.mol2").is_file():
        raise RuntimeError("MOL2 coordinate export failed.")
    write_json(folder / "pose.json", metrics)


def dock(request, path):
    originals = [heavy_molecule(smiles) for smiles in request["candidates"]]
    keys = [Chem.MolToSmiles(mol) for mol in originals]
    if len(set(keys)) != len(keys):
        raise ValueError("The two candidate SMILES describe the same ligand state.")
    methods = ("pocket", "template") if request["method"] == "both" else (request["method"],)
    poses, problems = [], []
    for pdb in request["receptors"]:
        progress(path, f"Preparing the {pdb} receptor and co-crystal pocket…")
        try:
            receptor = receptor_data(pdb, Path(request["cache"]))
        except Exception as error:
            problems.append(f"{pdb}: {error}")
            continue
        for number, original in enumerate(originals, 1):
            start = conformer(original)
            core = common_core(original, receptor["ref"])
            kept = {}
            for method in methods:
                progress(path, f"Candidate {number}: {method} docking on {pdb}…")
                pose = f"c{number}-{pdb}-{method}"
                folder = path / pose
                folder.mkdir()
                try:
                    seed = guided_seed(start, receptor["ref"], core) if method == "template" else start
                    mol, scores = vina_pose(seed, original, receptor, folder, method)
                    alternatives = [quality(mol, cid, receptor, core, scores[index] if index < len(scores) else None)
                                    for index, cid in enumerate(conf.GetId() for conf in mol.GetConformers())]
                    index, metrics = min(enumerate(alternatives), key=lambda item: ordering(item[1]))
                    selected = mol.GetConformers()[index]
                    metrics.update(pose=pose, receptor=pdb, template=REFERENCES[pdb], approach=method,
                                   candidate=number, smiles=keys[number - 1], screened=len(alternatives))
                    write_pose(mol, selected.GetId(), receptor, folder, metrics)
                    kept[method] = (metrics, Chem.RemoveHs(Chem.Mol(mol, confId=selected.GetId())))
                    poses.append(metrics)
                except Exception as error:
                    problems.append(f"Candidate {number}, {pdb}, {method}: {error}")
            if len(kept) == 2:
                try:
                    rmsd = round(rdMolAlign.CalcRMS(kept["pocket"][1], kept["template"][1]), 2)
                except (ValueError, RuntimeError):
                    rmsd = None
                for metrics, _ in kept.values():
                    metrics["method_rmsd"] = rmsd
    if not poses:
        raise RuntimeError("No poses were produced. " + " ".join(problems))
    ranked = []
    for number in range(1, len(originals) + 1):
        group = sorted((pose for pose in poses if pose["candidate"] == number), key=ordering)
        for rank, pose in enumerate(group, 1):
            pose["rank"] = rank
            pose["template_supported"] = supported(pose)
            ranked.append(pose)
            write_json(path / pose["pose"] / "pose.json", pose)
    return {"poses": ranked, "warnings": problems}


def main():
    request = json.load(sys.stdin)
    path = Path(request["path"])
    try:
        if request["action"] == "dock":
            result = dock(request, path)
        else:
            from docking_parameters import prepare
            result = prepare(request, path)
        write_json(path / "status.json", dict(result, status="done"))
    except Exception as error:
        write_json(path / "status.json", {"status": "error", "message": str(error)})
        raise


if __name__ == "__main__":
    main()
