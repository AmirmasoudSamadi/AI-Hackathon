"""Protonation worker: runs PROPKA and PDB2PQR, prints JSON.

It runs as its own process, not inside server.py, because propka/pdb2pqr need a
Python they support (3.5.1 breaks on 3.14) and server.py stays standard library
only. server.py finds that interpreter with PKA_PYTHON (see PKA_PYTHON there).

    <pka-python> -I app/protonate.py   # JSON request on stdin, JSON on stdout
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# UI force fields -> the force field PDB2PQR knows.
FORCE_FIELDS = {
    "ff14sb": "AMBER",
    "ff19sb": "AMBER",
    "ff99sbildn": "AMBER",
    "charmm36m": "CHARMM",
}


WATER = {"HOH", "WAT"}


def ligand_names(text):
    """Non-water HETATM residue names in a PDB or PQR."""
    names = set()
    for line in text.splitlines():
        if line.startswith(("ATOM", "HETATM")):
            resn = line[17:20].strip()
            if resn and resn not in WATER:
                names.add(resn)
    return names


# Secondary-structure records: PDB2PQR drops them, so the viewer would draw a
# prepared structure as one long loop. Carry them over to its output.
SS_RECORDS = ("HELIX ", "SHEET ", "SSBOND")


def carry_ss_records(source, prepared):
    records = [ln for ln in source.splitlines() if ln.startswith(SS_RECORDS)]
    if not records:
        return prepared
    lines = prepared.splitlines()
    # They belong before the coordinates.
    for i, line in enumerate(lines):
        if line.startswith(("ATOM", "HETATM", "MODEL")):
            return "\n".join(lines[:i] + records + lines[i:]) + "\n"
    return prepared


def strip_hetatm(pdb_text):
    keep = [ln for ln in pdb_text.splitlines() if not ln.startswith(("HETATM", "ANISOU"))]
    return "\n".join(keep) + "\n"


def state_of(group, ph):
    """Protonation state for one titratable group at this pH.

    PROPKA gives a pKa per group; the state follows from comparing it to the pH.
    An acidic group (charge -1) is neutral when protonated, a basic one (+1) is
    charged when protonated.
    """
    pka = group.pka_value
    protonated = ph < pka
    basic = group.charge > 0
    if group.type == "HIS":
        # PROPKA says whether His is charged, not which neutral tautomer it is;
        # HID vs HIE comes from the H-bond network in the next step.
        state = "HIP" if protonated else "HID/HIE"
    elif basic:
        state = "charged (+1)" if protonated else "neutral"
    else:
        state = "neutral" if protonated else "charged (-1)"
    return {
        "state": state,
        "protonated": protonated,
        # Within a pH unit of the target the call is close; worth a human eye.
        "borderline": abs(pka - ph) < 1.0,
    }


def run_propka(pdb_path, keep_protons):
    import propka.run

    optargs = ["--quiet"]
    if keep_protons:
        optargs.append("--keep-protons")
    mol = propka.run.single(str(pdb_path), optargs=optargs, write_pka=False)
    conformation = mol.conformations[mol.conformation_names[0]]
    return [g for g in conformation.groups if g.titratable]


def run_pdb2pqr(pdb_path, work, ph, force_field, keep_protons):
    """Return (pdb_text, pqr_text) for the protonated structure, or raise."""
    pqr = work / "out.pqr"
    out_pdb = work / "out.pdb"
    cmd = [
        sys.executable, "-m", "pdb2pqr",
        f"--ff={force_field}",
        "--titration-state-method=propka",
        f"--with-ph={ph}",
        "--keep-chain",
        f"--pdb-output={out_pdb}",
        str(pdb_path), str(pqr),
    ]
    if keep_protons:
        cmd.insert(-2, "--keep-protons")
    run = subprocess.run(cmd, capture_output=True, text=True)
    if not out_pdb.exists():
        # Keep everything it printed: the last line is often just "RuntimeError",
        # while the reason (an unknown residue, a broken chain) is further up.
        output = ((run.stderr or "") + (run.stdout or "")).strip()
        tail = [ln for ln in output.splitlines() if ln.strip()]
        error = RuntimeError("PDB2PQR failed: " + (tail[-1] if tail else "no output"))
        error.detail = output
        raise error
    return out_pdb.read_text(), (pqr.read_text() if pqr.exists() else None)


def describe_commands(ph, force_field, keep_protons, include_hetatm):
    """The equivalent command line, for the page to show.

    PROPKA runs through its Python API here, so its line is the equivalent
    rather than a transcript; the PDB2PQR line is what actually runs.
    """
    propka = "propka3 --quiet"
    if keep_protons:
        propka += " --keep-protons"
    propka += " input.pdb"

    pdb2pqr = (f"pdb2pqr --ff={force_field} --titration-state-method=propka "
               f"--with-ph={ph} --keep-chain --pdb-output=prepared.pdb")
    if keep_protons:
        pdb2pqr += " --keep-protons"
    pdb2pqr += " input.pdb prepared.pqr"

    lines = []
    if not include_hetatm:
        lines.append("# HETATM records are stripped from input.pdb first")
    lines += [propka, pdb2pqr]
    return "\n".join(lines)


def main():
    request = json.load(sys.stdin)
    ph = float(request.get("ph", 7.4))
    keep_protons = bool(request.get("keepProtons"))
    force_field = FORCE_FIELDS.get(request.get("forceField", "ff14sb"), "AMBER")
    pdb_text = request["pdb"]
    if not request.get("includeHetatm"):
        pdb_text = strip_hetatm(pdb_text)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pdb_path = work / "in.pdb"
        pdb_path.write_text(pdb_text)

        groups = []
        for group in run_propka(pdb_path, keep_protons):
            atom = group.atom
            groups.append({
                "chain": atom.chain_id.strip() or "A",
                "resNum": atom.res_num,
                "resName": atom.res_name.strip(),
                "type": group.type,
                "pka": round(group.pka_value, 2),
                "modelPka": round(group.model_pka, 2),
                # How far the environment pushed this pKa off the model value.
                "shift": round(group.pka_value - group.model_pka, 2),
                **state_of(group, ph),
            })

        structure = None
        pqr_text = None
        warning = None
        warning_detail = ""
        dropped = []
        try:
            structure, pqr_text = run_pdb2pqr(pdb_path, work, ph, force_field, keep_protons)
            structure = carry_ss_records(request["pdb"], structure)
        except Exception as err:
            # The pKa values are still worth returning without the structure.
            warning = str(err)
            warning_detail = getattr(err, "detail", "")

        if pqr_text:
            # PDB2PQR has no parameters for ligands without a MOL2, so they fall
            # out of the PQR even though they survive in the PDB. Say which.
            dropped = sorted(ligand_names(pdb_text) - ligand_names(pqr_text))

    json.dump({
        "command": describe_commands(ph, force_field, keep_protons,
                                     bool(request.get("includeHetatm"))),
        "ph": ph,
        "forceField": force_field,
        "groups": groups,
        "structure": structure,
        "pqr": pqr_text,
        "droppedLigands": dropped,
        "warning": warning,
        "warningDetail": warning_detail,
    }, sys.stdout)


if __name__ == "__main__":
    main()
