"""Cleanup worker: resolve ALTLOCs and drop junk atoms, print JSON.

This is stage 1, before anything is built or protonated. Everything downstream
assumes one conformer per residue: mixing altloc A of one residue with altloc B
of its neighbour invents clashes that were never in the crystal, and those are
exactly what later stops a sidechain builder.

Standard library only, so it runs under the server's own Python.

    python3 -I app/cleanup.py   # JSON request on stdin, JSON on stdout

Request: {"pdb": deposited PDB text,
          "altloc": "occupancy" | "first",   # how to choose between conformers
          "dropZeroOccupancy": bool}
Reply:   {"structure": PDB text, "report": {...}, "command": str}
"""

import json
import sys
from collections import defaultdict

COORD = ("ATOM  ", "HETATM")


def parse(line):
    return {
        "name": line[12:16].strip(),
        "altloc": line[16],
        "resn": line[17:20].strip(),
        "chain": line[21],
        "resi": line[22:26].strip(),
        "icode": line[26],
        "occupancy": float(line[54:60] or 1.0),
    }


def blank_altloc(line):
    """Clear the altloc column; downstream tools expect a single conformer."""
    return line[:16] + " " + line[17:]


def choose_conformers(lines, rule):
    """Pick one altloc per residue. Returns {residue key: altloc} for the rest.

    Occupancy is summed over the whole residue rather than compared atom by
    atom, so one conformer wins throughout and no residue ends up half A half B.
    """
    totals = defaultdict(lambda: defaultdict(float))
    order = defaultdict(list)
    for line in lines:
        if not line.startswith(COORD):
            continue
        atom = parse(line)
        if atom["altloc"] == " ":
            continue
        key = (atom["chain"], atom["resi"], atom["icode"])
        totals[key][atom["altloc"]] += atom["occupancy"]
        if atom["altloc"] not in order[key]:
            order[key].append(atom["altloc"])

    chosen = {}
    for key, by_altloc in totals.items():
        if rule == "first":
            chosen[key] = sorted(by_altloc)[0]
        else:
            # Highest total occupancy; ties go to the earlier letter, which is
            # what "take A" does by accident and is right only by chance.
            chosen[key] = max(sorted(by_altloc), key=lambda a: by_altloc[a])
    return chosen, totals


def main():
    request = json.load(sys.stdin)
    rule = request.get("altloc", "occupancy")
    drop_zero = bool(request.get("dropZeroOccupancy", True))
    lines = request["pdb"].splitlines()

    chosen, totals = choose_conformers(lines, rule)

    kept, dropped_altloc, dropped_zero = [], 0, 0
    for line in lines:
        if not line.startswith(COORD):
            if not line.startswith("ANISOU"):
                kept.append(line)
            continue
        atom = parse(line)
        key = (atom["chain"], atom["resi"], atom["icode"])
        if atom["altloc"] != " " and chosen.get(key) != atom["altloc"]:
            dropped_altloc += 1
            continue
        if drop_zero and atom["occupancy"] == 0.0:
            dropped_zero += 1
            continue
        kept.append(blank_altloc(line) if atom["altloc"] != " " else line)

    # What was decided, so it can be read rather than taken on trust.
    decisions = []
    for (chain, resi, icode), altloc in sorted(chosen.items(), key=lambda kv: (kv[0][0], int(kv[0][1]))):
        by_altloc = totals[(chain, resi, icode)]
        decisions.append({
            "chain": chain, "resi": int(resi), "chose": altloc,
            "over": sorted(a for a in by_altloc if a != altloc),
            "occupancy": round(by_altloc[altloc], 2),
            # A near-tie means the crystal didn't really prefer one: worth a look.
            "close": len(by_altloc) > 1
                     and max(by_altloc.values()) - sorted(by_altloc.values())[-2] < 0.2,
        })

    rule_text = "highest total occupancy" if rule == "occupancy" else "first altloc letter"
    command = (f"# No external tool: conformers picked in app/cleanup.py by {rule_text}"
               + (", zero-occupancy atoms dropped" if drop_zero else ""))

    json.dump({
        "structure": "\n".join(kept) + "\n",
        "command": command,
        "report": {
            "residues": len(decisions),
            "droppedAltloc": dropped_altloc,
            "droppedZeroOccupancy": dropped_zero,
            "close": [d for d in decisions if d["close"]],
            "decisions": decisions,
        },
    }, sys.stdout)


if __name__ == "__main__":
    main()
