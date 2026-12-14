"""Sidechain and loop worker: completes a deposited structure, prints JSON.

Like protonate.py it runs as its own process, under whichever Python has the
engine installed (server.py picks it), so server.py stays standard library only.

    <python> -I app/sidechains.py   # JSON request on stdin, JSON on stdout

Request: {"engine": "spruce" | "promod3" | "alphafold",
          "pdb": deposited PDB text (with SEQRES and REMARK 465/470),
          "loops": bool,                       # also model missing internal segments
          "loopDb": path,                      # spruce only, optional
          "alphafold": {chain: {"pdb": AlphaFold DB model text}}}
Reply:   {"structure": PDB text (heavy atoms; hydrogens come from the protonation
          stage afterwards), "missing": {...}, "built": {...}, "notes": [...]}

Only internal gaps are modelled: missing termini are usually disordered tails,
and building them invents more than it fixes.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

WATER = {"HOH", "WAT", "DOD"}
THREE_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q", "GLU": "E",
    "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F",
    "PRO": "P", "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V", "MSE": "M",
}

MISSING_RES = re.compile(r"^REMARK 465\s+(?:\d+\s+)?([A-Z0-9]{1,3})\s+(\S)\s+(-?\d+)([A-Z]?)\s*$")
MISSING_ATOMS = re.compile(r"^REMARK 470\s+(?:\d+\s+)?([A-Z0-9]{1,3})\s+(\S)\s*(-?\d+)([A-Z]?)\s+(\S.*)$")


# --- Reading what the deposited file says is missing ------------------------

def atom_records(text):
    """ATOM/HETATM lines as dicts, first altloc only, first model only."""
    out = []
    for line in text.splitlines():
        if line.startswith("ENDMDL"):
            break
        if not line.startswith(("ATOM", "HETATM")):
            continue
        if line[16] not in (" ", "A"):
            continue
        out.append({
            "line": line, "het": line.startswith("HETATM"),
            "name": line[12:16].strip(), "resn": line[17:20].strip(),
            "chain": line[21], "resi": int(line[22:26]), "icode": line[26].strip(),
            "xyz": (float(line[30:38]), float(line[38:46]), float(line[46:54])),
            "elem": (line[76:78].strip() or line[12:14].strip()).upper(),
        })
    return out


def find_missing(text, atoms):
    """Internal gaps (REMARK 465) and incomplete sidechains (REMARK 470)."""
    observed = {}
    for a in atoms:
        if not a["het"] or a["resn"] == "MSE":
            observed.setdefault(a["chain"], set()).add(a["resi"])

    gaps_by_chain = {}
    partial = []
    for line in text.splitlines():
        m = MISSING_RES.match(line)
        if m:
            resn, chain, resi = m.group(1), m.group(2), int(m.group(3))
            gaps_by_chain.setdefault(chain, []).append((resi, resn))
            continue
        m = MISSING_ATOMS.match(line)
        if m:
            partial.append({"chain": m.group(2), "resi": int(m.group(3)), "resn": m.group(1),
                            "atoms": m.group(5).split()})

    gaps = []
    for chain, residues in gaps_by_chain.items():
        residues.sort()
        start = prev = residues[0][0]
        names = [residues[0][1]]
        for resi, resn in residues[1:]:
            if resi != prev + 1:
                gaps.append({"chain": chain, "from": start, "to": prev, "residues": names})
                start, names = resi, []
            names.append(resn)
            prev = resi
        gaps.append({"chain": chain, "from": start, "to": prev, "residues": names})
    # Internal only: the residues just before and after must be observed. (A
    # min/max test fails for fusions numbered out of order, e.g. 1002-1161.)
    gaps = [g for g in gaps
            if g["from"] - 1 in observed.get(g["chain"], ()) and g["to"] + 1 in observed.get(g["chain"], ())]
    return {"gaps": gaps, "partial": partial}


def strip_hydrogens(text):
    keep = []
    for line in text.splitlines():
        if line.startswith(("ATOM", "HETATM")):
            elem = line[76:78].strip() or line[12:14].strip()
            if elem.upper() in ("H", "D"):
                continue
        if line.startswith("ANISOU"):
            continue
        keep.append(line)
    return "\n".join(keep) + "\n"


def residue_keys(text):
    return {(a["chain"], a["resi"], a["icode"]) for a in atom_records(text) if not a["het"]}


# --- Spruce (OpenEye) --------------------------------------------------------

def run_spruce(request, missing, notes):
    from openeye import oechem, oespruce

    if not oechem.OEChemIsLicensed() or not oespruce.OESpruceIsLicensed():
        raise RuntimeError("The OpenEye license doesn't cover Spruce, or the license file wasn't found.")

    # Spruce explains itself through OEThrow, which otherwise goes to stderr and
    # is lost on a successful exit. Capture it so the page can show the lot.
    captured = oechem.oeosstream()
    oechem.OEThrow.SetOutputStream(captured)
    oechem.OEThrow.SetLevel(oechem.OEErrorLevel_Warning)
    ifs = oechem.oemolistream()
    ifs.SetFormat(oechem.OEFormat_PDB)
    ifs.SetFlavor(oechem.OEFormat_PDB, oechem.OEIFlavor_PDB_Default | oechem.OEIFlavor_PDB_DATA)
    ifs.openstring(strip_hydrogens(request["pdb"]))
    mol = oechem.OEGraphMol()
    if not oechem.OEReadMolecule(ifs, mol):
        raise RuntimeError("Spruce couldn't read the structure.")

    if not oespruce.OEBuildSidechains(mol):
        notes.append("Spruce reported a problem building some sidechains; see the engine output.")

    if request.get("loops") and missing["gaps"]:
        loop_db = request.get("loopDb") or ""
        if not loop_db:
            notes.append("Loops not built: Spruce needs its loop database. Point to it under Spruce options.")
        elif not Path(loop_db).exists():
            notes.append(f"Loops not built: no loop database at {loop_db}.")
        else:
            opts = oespruce.OELoopBuilderOptions()
            opts.SetLoopDBFilename(loop_db)
            if not oespruce.OEBuildLoops(mol, oespruce.OESidechainBuilderOptions(), opts):
                notes.append("Spruce couldn't close every loop; some gaps remain.")

    ofs = oechem.oemolostream()
    ofs.SetFormat(oechem.OEFormat_PDB)
    ofs.openstring()
    oechem.OEWriteMolecule(ofs, mol)
    request["engineOutput"] = captured.str().decode("utf-8", "replace")
    return ofs.GetString().decode("utf-8")


# --- ProMod3 -----------------------------------------------------------------

def run_promod3(request, missing, notes):
    import ost
    from ost import io, mol as omol, seq
    from promod3 import modelling

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.pdb"
        src.write_text(strip_hydrogens(request["pdb"]))
        ent, seqres = io.LoadPDB(str(src), seqres=True)

        if not request.get("loops") or not missing["gaps"]:
            # Sidechains only: keep the deposited backbone and residues as they are.
            modelling.ReconstructSidechains(ent, keep_sidechains=True)
            out = Path(tmp) / "out.pdb"
            io.SavePDB(ent, str(out))
            return out.read_text()

        alns, names, numbering = seq.AlignmentList(), [], []
        for chain in ent.chains:
            view = ent.Select(f"cname='{chain.name}' and peptide=true")
            residues = view.residues
            full = seqres.FindSequence(chain.name) if seqres.IsValid() else None
            if len(residues) < 2 or full is None or not full.IsValid():
                continue
            observed = "".join(r.one_letter_code for r in residues)
            aln = seq.alg.GlobalAlign(seq.CreateSequence("trg", str(full)),
                                      seq.CreateSequence("obs", observed), seq.alg.BLOSUM62)[0]
            trg, obs = str(aln.GetSequence(0)), str(aln.GetSequence(1))
            # Crop to the observed span (no tails), and work out the deposited
            # residue number of every target position: observed ones keep theirs,
            # gap residues count on from the residue before. This copes with
            # numbering that jumps (fusion constructs, insertions).
            cols = [i for i, c in enumerate(obs) if c != "-"]
            t_str, o_str, numbers = "", "", []
            k, prev = 0, None
            for i in range(cols[0], cols[-1] + 1):
                t_str += trg[i]
                o_str += obs[i]
                if obs[i] != "-":
                    prev = residues[k].number.num
                    k += 1
                    if trg[i] != "-":
                        numbers.append(prev)
                elif trg[i] != "-":
                    prev += 1
                    numbers.append(prev)
            cropped = seq.CreateAlignment(seq.CreateSequence("trg", t_str), seq.CreateSequence("obs", o_str))
            cropped.AttachView(1, view)
            alns.append(cropped)
            names.append(chain.name)
            numbering.append(numbers)

        if not alns:
            notes.append("No SEQRES to model loops from; rebuilt sidechains only.")
            modelling.ReconstructSidechains(ent, keep_sidechains=True)
            final = ent
        else:
            raw = modelling.BuildRawModel(alns, chain_names=names)
            final = modelling.BuildFromRawModel(raw)
            # ProMod3 numbers residues 1..n along the target; put the deposited
            # numbers back. Renumber from the end so no two residues collide.
            edi = final.EditXCS()
            for chain, numbers in zip(final.chains, numbering):
                for res in reversed(list(chain.residues)):
                    edi.SetResidueNumber(res, omol.ResNum(numbers[res.number.num - 1] + 100000))
                for res in chain.residues:
                    edi.SetResidueNumber(res, omol.ResNum(res.number.num - 100000))

        out = Path(tmp) / "out.pdb"
        io.SavePDB(final, str(out))
        text = out.read_text()

    # ProMod3 models the protein only: put ligands and waters back.
    have = residue_keys(text)
    hets = [a["line"] for a in atom_records(request["pdb"])
            if a["het"] and (a["chain"], a["resi"], a["icode"]) not in have and a["elem"] not in ("H", "D")]
    body = [ln for ln in text.splitlines() if ln.startswith(("ATOM", "HETATM", "TER"))]
    return "\n".join(body + hets + ["END"]) + "\n"


# --- AlphaFold DB grafting ---------------------------------------------------

def kabsch(mobile, target):
    """Rotation R and shift t so that mobile @ R.T + t best fits target."""
    import numpy as np

    mobile, target = np.asarray(mobile), np.asarray(target)
    mc, tc = mobile.mean(axis=0), target.mean(axis=0)
    u, _, vt = np.linalg.svd((mobile - mc).T @ (target - tc))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    rot = vt.T @ np.diag([1, 1, d]) @ u.T
    return rot, tc - mc @ rot.T


def pdb_line(template, name, resn, chain, resi, xyz, elem):
    return ("ATOM  {serial:5d} {name:<4s} {resn:>3s} {chain}{resi:4d}    "
            "{x:8.3f}{y:8.3f}{z:8.3f}  1.00 50.00          {elem:>2s}").format(
        serial=0, name=(" " + name if len(name) < 4 else name), resn=resn, chain=chain,
        resi=resi, x=xyz[0], y=xyz[1], z=xyz[2], elem=elem)


def run_alphafold(request, missing, notes):
    import numpy as np

    atoms = atom_records(strip_hydrogens(request["pdb"]))
    models = request.get("alphafold") or {}
    by_res = {}
    for a in atoms:
        by_res.setdefault((a["chain"], a["resi"]), []).append(a)

    added = {}  # (chain, resi) -> list of new ATOM lines
    for chain, info in models.items():
        af = {}
        for a in atom_records(info["pdb"]):
            af.setdefault(a["resi"], {})[a["name"]] = a
        # PDB and UniProt numbering usually differ by a constant per chain: find
        # the offset under which the observed residue names match the model's.
        observed = {a["resi"]: a["resn"] for a in atoms if a["chain"] == chain and not a["het"]}
        model_seq = {r: next(iter(at.values()))["resn"] for r, at in af.items()}
        best, best_hits = None, 0
        for offset in range(-2000, 2001):
            hits = sum(1 for r, n in observed.items() if model_seq.get(r + offset) == n)
            if hits > best_hits:
                best, best_hits = offset, hits
        if not observed or best_hits < 0.8 * len(observed):
            notes.append(f"Chain {chain}: the AlphaFold model's sequence doesn't line up; skipped.")
            continue

        def unp(resi, offset=best):
            return resi + offset

        def backbone_pairs(resis):
            mob, tgt = [], []
            for r in resis:
                u = unp(r)
                mine = {a["name"]: a for a in by_res.get((chain, r), [])}
                theirs = af.get(u, {}) if u else {}
                for n in ("N", "CA", "C"):
                    if n in mine and n in theirs:
                        mob.append(theirs[n]["xyz"])
                        tgt.append(mine[n]["xyz"])
            return mob, tgt

        # Missing segments: fit on up to 4 observed residues each side, then copy.
        if request.get("loops"):
            for gap in (g for g in missing["gaps"] if g["chain"] == chain):
                flank = [r for r in range(gap["from"] - 4, gap["from"])] + \
                        [r for r in range(gap["to"] + 1, gap["to"] + 5)]
                mob, tgt = backbone_pairs([r for r in flank if (chain, r) in by_res])
                if len(mob) < 6:
                    notes.append(f"Chain {chain} {gap['from']}–{gap['to']}: too little overlap with the AlphaFold model.")
                    continue
                rot, shift = kabsch(mob, tgt)
                for resi, resn in zip(range(gap["from"], gap["to"] + 1), gap["residues"]):
                    theirs = af.get(unp(resi))
                    if not theirs:
                        continue
                    added[(chain, resi)] = [
                        pdb_line(None, n, resn, chain, resi, np.asarray(a["xyz"]) @ rot.T + shift, a["elem"])
                        for n, a in theirs.items() if a["elem"] != "H"]

        # Incomplete sidechains: fit that residue's backbone, copy the missing atoms.
        for p in (p for p in missing["partial"] if p["chain"] == chain):
            mob, tgt = backbone_pairs([p["resi"]])
            theirs = af.get(unp(p["resi"]), {})
            if len(mob) < 3:
                continue
            rot, shift = kabsch(mob, tgt)
            added[(chain, p["resi"])] = added.get((chain, p["resi"]), []) + [
                pdb_line(None, n, p["resn"], chain, p["resi"], np.asarray(theirs[n]["xyz"]) @ rot.T + shift,
                         theirs[n]["elem"])
                for n in p["atoms"] if n in theirs]

    if not models:
        raise RuntimeError("No AlphaFold model matches this entry's chains (no UniProt mapping).")

    # Rebuild the file in residue order with the new atoms slotted in.
    lines, done = [], set()
    polymer = [a for a in atoms if not a["het"]]
    hets = [a for a in atoms if a["het"]]
    chains = list(dict.fromkeys(a["chain"] for a in polymer))
    for chain in chains:
        keys = sorted({a["resi"] for a in polymer if a["chain"] == chain} |
                      {r for (c, r) in added if c == chain})
        for resi in keys:
            lines += [a["line"] for a in by_res.get((chain, resi), []) if not a["het"]]
            lines += added.get((chain, resi), [])
            done.add((chain, resi))
        lines.append("TER")
    lines += [a["line"] for a in hets]
    notes.append("AlphaFold segments are placed rigidly, not minimized: expect small kinks at the joins.")
    return "\n".join(lines + ["END"]) + "\n"


ENGINES = {"spruce": run_spruce, "promod3": run_promod3, "alphafold": run_alphafold}


def describe_commands(request, missing):
    """What this stage runs, for the page to show.

    None of these engines is driven through a command line: Spruce and ProMod3
    are Python toolkits, and the AlphaFold graft is our own code. So this is the
    equivalent API call, not a command you could paste into a shell.
    """
    engine = request.get("engine")
    loops = request.get("loops") and missing["gaps"]
    if engine == "spruce":
        lines = ["# OpenEye ships Spruce as a toolkit, not a CLI; this is what runs:",
                 "from openeye import oechem, oespruce",
                 "oespruce.OEBuildSidechains(mol)"]
        if loops:
            db = request.get("loopDb") or "<loop database>"
            lines += ["opts = oespruce.OELoopBuilderOptions()",
                      f"opts.SetLoopDBFilename({db!r})",
                      "oespruce.OEBuildLoops(mol, oespruce.OESidechainBuilderOptions(), opts)"]
        return "\n".join(lines)
    if engine == "promod3":
        lines = ["# ProMod3 is a Python library; this is what runs:",
                 "from promod3 import modelling"]
        lines += (["modelling.BuildFromRawModel(modelling.BuildRawModel(alignments))"] if loops
                  else ["modelling.ReconstructSidechains(ent, keep_sidechains=True)"])
        return "\n".join(lines)
    if engine == "alphafold":
        return ("# No engine: missing segments are copied from the AlphaFold DB model\n"
                "# fetched from https://alphafold.ebi.ac.uk/api/prediction/<accession>")
    return ""


def main():
    request = json.load(sys.stdin)
    engine = ENGINES.get(request.get("engine"))
    if engine is None:
        raise SystemExit(f"Unknown engine {request.get('engine')!r}")
    atoms = atom_records(request["pdb"])
    missing = find_missing(request["pdb"], atoms)
    notes = []
    structure = engine(request, missing, notes)

    # Which sidechains actually came out complete. REMARK 470 says what the
    # deposited file was missing; claiming all of those as rebuilt would be a
    # lie whenever the engine gives up on one, so check the atoms are there.
    rebuilt_atoms = {}
    for a in atom_records(structure):
        if not a["het"]:
            rebuilt_atoms.setdefault((a["chain"], a["resi"]), set()).add(a["name"])
    done_sidechains, failed_sidechains = [], []
    for p_res in missing["partial"]:
        have = rebuilt_atoms.get((p_res["chain"], p_res["resi"]), set())
        label = f"{p_res['resn']} {p_res['resi']} {p_res['chain']}"
        gone = [name for name in p_res["atoms"] if name not in have]
        (failed_sidechains if gone else done_sidechains).append(label)
    if failed_sidechains:
        notes.append(f"{len(failed_sidechains)} sidechains are still incomplete: "
                     + ", ".join(failed_sidechains[:8])
                     + (" …" if len(failed_sidechains) > 8 else ""))

    after = residue_keys(structure)
    built_gaps = [g for g in missing["gaps"]
                  if all((g["chain"], r, "") in after for r in range(g["from"], g["to"] + 1))]
    json.dump({
        "command": describe_commands(request, missing),
        "structure": structure,
        "missing": {"gaps": len(missing["gaps"]),
                    "gapResidues": sum(len(g["residues"]) for g in missing["gaps"]),
                    "partial": len(missing["partial"])},
        "built": {"loops": [{"chain": g["chain"], "from": g["from"], "to": g["to"]} for g in built_gaps],
                  "sidechains": done_sidechains,
                  "failedSidechains": failed_sidechains},
        "notes": notes,
        "engineOutput": request.get("engineOutput", ""),
    }, sys.stdout)


if __name__ == "__main__":
    main()
