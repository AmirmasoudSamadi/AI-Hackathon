"""Amber GAFF2 parameterization and validated OpenMM input export."""
from pathlib import Path
import shutil
import zipfile

import numpy as np
from openmm import (Context, CustomExternalForce, LocalEnergyMinimizer, NonbondedForce,
                    Platform, VerletIntegrator, XmlSerializer, unit)
from openmm.app import AmberInpcrdFile, AmberPrmtopFile, HBonds, PME
from parmed.amber import Rst7
from scipy.spatial import cKDTree
from rdkit import Chem

from docking_worker import command, progress


OPENMM_SCRIPT = '''"""Minimize the solvated complex with its exported Amber parameters."""
from pathlib import Path
from openmm import XmlSerializer, LangevinMiddleIntegrator, unit
from openmm.app import AmberPrmtopFile, AmberInpcrdFile, Simulation, PDBFile

root = Path(__file__).resolve().parent
top = AmberPrmtopFile(str(root / "complex.prmtop"))
coords = AmberInpcrdFile(str(root / "complex_relaxed.rst7"))
system = XmlSerializer.deserialize((root / "system.xml").read_text())
integrator = LangevinMiddleIntegrator(300 * unit.kelvin, 1 / unit.picosecond, 0.002 * unit.picoseconds)
simulation = Simulation(top.topology, system, integrator)
simulation.context.setPeriodicBoxVectors(*coords.boxVectors)
simulation.context.setPositions(coords.positions)
simulation.minimizeEnergy(maxIterations=1000)
state = simulation.context.getState(getPositions=True, getEnergy=True, enforcePeriodicBox=True)
print(state.getPotentialEnergy())
with (root / "minimized.pdb").open("w") as handle:
    PDBFile.writeFile(top.topology, state.getPositions(), handle)
simulation.saveState(str(root / "minimized-state.xml"))
'''


def receptor_for_leap(path):
    """Drop H atoms for LEaP and avoid peptide bonds across unresolved breaks."""
    groups = []
    lines = path.read_text().splitlines()
    for line in lines:
        if not line.startswith("ATOM  ") or line[76:78].strip() in ("H", "D"):
            continue
        key = line[21:27]
        if not groups or groups[-1][0] != key:
            groups.append((key, []))
        groups[-1][1].append(line)
    output = []
    previous_key, previous_c = "", None

    def atom_coordinate(residue, name):
        for line in residue:
            if line[12:16].strip() == name:
                return np.array([float(line[i:i + 8]) for i in (30, 38, 46)])
        return None

    for key, residue in groups:
        group_n = atom_coordinate(residue, "N")
        if previous_key and (key[0] != previous_key[0] or group_n is None or previous_c is None
                             or np.linalg.norm(group_n - previous_c) > 2.1):
            output.append("TER")
        output.extend(residue)
        previous_key, previous_c = key, atom_coordinate(residue, "C")
    return "\n".join(output + ["TER", "END"]) + "\n"


def relax_openmm(folder):
    top = AmberPrmtopFile(str(folder / "complex.prmtop"))
    coords = AmberInpcrdFile(str(folder / "complex.rst7"))
    atoms = list(top.topology.atoms())
    if len(atoms) != len(coords.positions) or coords.boxVectors is None:
        raise RuntimeError("Amber topology and coordinates do not define a matched periodic system.")
    system = top.createSystem(nonbondedMethod=PME, nonbondedCutoff=1.0 * unit.nanometers,
                              constraints=HBonds)
    nonbonded = next(force for force in system.getForces() if isinstance(force, NonbondedForce))
    net = sum(nonbonded.getParticleParameters(i)[0].value_in_unit(unit.elementary_charge)
              for i in range(system.getNumParticles()))
    if abs(net) > 0.05:
        raise RuntimeError(f"The solvated system was not neutralized (charge {net:+.2f} e).")

    restraints = CustomExternalForce("0.5*pos_k*periodicdistance(x,y,z,x0,y0,z0)^2")
    restraints.addGlobalParameter("pos_k", 1000.0)
    for axis in ("x0", "y0", "z0"):
        restraints.addPerParticleParameter(axis)
    initial_positions = coords.positions.value_in_unit(unit.nanometers)
    solute = [atom.index for atom in atoms if atom.residue.name not in ("HOH", "WAT", "NA", "CL", "Na+", "Cl-")]
    for idx in solute:
        if atoms[idx].element is not None and atoms[idx].element.atomic_number > 1:
            restraints.addParticle(idx, initial_positions[idx])
    index = system.addForce(restraints)
    integrator = VerletIntegrator(0.001 * unit.picoseconds)
    context = Context(system, integrator, Platform.getPlatformByName("CPU"), {"Threads": "4"})
    context.setPeriodicBoxVectors(*coords.boxVectors)
    context.setPositions(coords.positions)
    initial = context.getState(getEnergy=True).getPotentialEnergy().value_in_unit(unit.kilojoules_per_mole)
    if not np.isfinite(initial):
        raise RuntimeError("OpenMM could not evaluate a finite initial potential energy.")
    LocalEnergyMinimizer.minimize(context, 25.0, 250)
    context.setParameter("pos_k", 0.0)
    state = context.getState(getEnergy=True, getPositions=True)
    relaxed = state.getPotentialEnergy().value_in_unit(unit.kilojoules_per_mole)
    positions = state.getPositions(asNumpy=True).value_in_unit(unit.angstrom)
    if not np.isfinite(relaxed) or not np.all(np.isfinite(positions)) or relaxed > initial + 1:
        raise RuntimeError("OpenMM clash relaxation failed its energy check.")
    # Covalent pairs and force-field exclusions are not steric overlaps.
    excluded = {tuple(sorted(nonbonded.getExceptionParameters(i)[:2]))
                for i in range(nonbonded.getNumExceptions())}
    for first, second in cKDTree(positions[solute]).query_pairs(0.85):
        if tuple(sorted((solute[first], solute[second]))) not in excluded:
            raise RuntimeError("Severe solute overlaps remain after restrained relaxation; inspect or rebuild the pose.")
    del context
    system.removeForce(index)
    (folder / "system.xml").write_text(XmlSerializer.serialize(system))
    amber = Rst7.open(str(folder / "complex.rst7"))
    amber.coordinates = positions.reshape(1, -1, 3)
    amber.write(str(folder / "complex_relaxed.rst7"))
    final = AmberInpcrdFile(str(folder / "complex_relaxed.rst7"))
    if len(final.positions) != len(atoms) or final.boxVectors is None:
        raise RuntimeError("The relaxed Amber restart did not round-trip in OpenMM.")
    return len(atoms), initial, relaxed


def prepare(request, path):
    source = Path(request["source"])
    pose = request["pose"]
    method = request["charge_method"]
    folder = path / pose
    folder.mkdir()
    for filename in ("ligand.sdf", "ligand.pdb", "receptor.pdb", "complex.pdb", "pose.json", "vina.log", "reference.sdf"):
        shutil.copy2(source / filename, folder)
    ligand, = list(Chem.SDMolSupplier(str(folder / "ligand.sdf"), removeHs=False))
    if ligand is None:
        raise ValueError("Could not read the docked ligand for parameterization.")
    charge = Chem.GetFormalCharge(ligand)
    progress(path, f"Assigning GAFF2 types and {'AM1-BCC' if method == 'bcc' else 'Gasteiger'} charges…")
    command("antechamber", ["-i", "ligand.sdf", "-fi", "sdf", "-o", "ligand.mol2",
                           "-fo", "mol2", "-at", "gaff2", "-c", method, "-nc", charge,
                           "-rn", "LIG", "-s", 2], folder, timeout=480, log=folder / "antechamber.log")
    command("parmchk2", ["-i", "ligand.mol2", "-f", "mol2", "-o", "ligand.frcmod", "-s", "gaff2"],
            folder, log=folder / "parmchk2.log")
    (folder / "receptor_for_leap.pdb").write_text(receptor_for_leap(folder / "receptor.pdb"))
    (folder / "leap.in").write_text("""source leaprc.protein.ff14SB
source leaprc.gaff2
source leaprc.water.tip3p
LIG = loadMol2 ligand.mol2
loadAmberParams ligand.frcmod
saveOff LIG ligand.lib
protein = loadPdb receptor_for_leap.pdb
complex = combine {protein LIG}
check complex
savePdb complex complex_unsolvated.pdb
solvateBox complex TIP3PBOX 10.0
addIonsRand complex Na+ 0
addIonsRand complex Cl- 0
saveAmberParm complex complex.prmtop complex.rst7
quit
""")
    progress(path, "Building the solvated ff14SB / GAFF2 / TIP3P complex…")
    leap = command("tleap", ["-f", "leap.in"], folder, timeout=240, log=folder / "tleap.log")
    if not all((folder / filename).is_file() for filename in ("complex.prmtop", "complex.rst7")):
        lines = [line.strip() for line in leap.splitlines() if "Error" in line or "FATAL" in line]
        raise RuntimeError("LEaP could not parameterize this complex. " + " | ".join(lines[-4:]))
    frcmod = (folder / "ligand.frcmod").read_text()
    if "ATTN, need revision" in frcmod:
        raise RuntimeError("Parmchk2 flagged missing ligand terms. Inspect ligand.frcmod before simulation.")
    progress(path, "Validating topology, coordinates, and initial energy in OpenMM…")
    atoms, initial_energy, relaxed_energy = relax_openmm(folder)
    (folder / "run_openmm.py").write_text(OPENMM_SCRIPT)
    (folder / "README.txt").write_text(f"""Simulation preparation for pose {pose}
Protein ff14SB; ligand GAFF2 with {method} charges; ligand net charge {charge:+d}.
TIP3P box with 10 Å padding and neutralizing ions (no specified bulk salt concentration).
OpenMM checked the {atoms}-atom periodic system and performed an initial restrained clash relaxation.
Potential energy before/after relaxation: {initial_energy:.3f} / {relaxed_energy:.3f} kJ/mol.
These system energies are not binding scores.
Run python run_openmm.py to minimize the exported system before equilibration.

Use complex.prmtop with complex_relaxed.rst7 to start from the relaxed coordinates.
The original solvated restart is complex.rst7. The serialized system has no positional restraints.
The input coordinates come from a docking hypothesis. Review the pose, protonation and omitted
waters/cofactors. Unresolved receptor gaps were not modeled; LEaP input has explicit chain breaks.

For a CHARMM/CGenFF workflow, use the ligand.sdf or ligand.mol2 and the receptor and complex PDBs
as structural inputs. Generate and validate CHARMM-compatible ligand RTF/PRM separately.
The supplied GAFF2 MOL2/FRCMOD and Amber topology are for the Amber/OpenMM workflow.
""")
    files = ("README.txt", "ligand.sdf", "ligand.pdb", "ligand.mol2", "ligand.frcmod", "ligand.lib",
             "reference.sdf", "receptor.pdb", "receptor_for_leap.pdb", "complex.pdb", "complex_unsolvated.pdb",
             "complex.prmtop", "complex.rst7", "complex_relaxed.rst7", "system.xml", "run_openmm.py", "leap.in",
             "antechamber.log", "parmchk2.log", "tleap.log", "pose.json", "vina.log")
    with zipfile.ZipFile(folder / "simulation.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in files:
            archive.write(folder / filename, filename)
    return {"pose": pose, "files": list(files) + ["simulation.zip"],
            "atoms": atoms, "initial_energy": round(initial_energy, 3),
            "relaxed_energy": round(relaxed_energy, 3),
            "charge": charge, "charge_method": method}
