# CDK2 docking and simulation input export

The Docking tab takes one or two ligand SMILES, including the desired charge
and stereochemistry. Use **Send to Docking** from a structure displayed in
Ligand prep or paste a SMILES into Docking directly. Dimorphite-DL displays up
to two candidate structures and reports when it generated more. The input
structure, if returned, is listed first, then states with smaller absolute
formal charge. This display order is not an energetic ranking. QupKake
reports individual transitions. Preview a site's changed structure to inspect
and send it as a candidate.

## Open-source installation

On a supported Linux or macOS computer, from the repo root:

```bash
conda env create -f app/docking-environment.yml
conda activate cdk2-docking
export DOCKING_PYTHON="$(command -v python)"
python app/server.py
```

If you run the server from a different environment, point `DOCKING_PYTHON`
at the docking environment's Python executable. The existing ligand
predictors can keep their own `LIGAND_PYTHON`, `QUPKAKE_PYTHON`, and
`XTBPATH` settings. The worker uses the conda-forge builds of AutoDock Vina,
AmberTools, Open Babel and OpenMM, and the open-source Meeko, RDKit and
PDBFixer packages. Vina supplies a docking score, and GAFF2 supplies ligand parameters
for the simulation.

The server listens on localhost and the worker fetches public receptor and
co-crystal coordinates from RCSB. It caches the reference files. Set
`DOCKING_RESULTS` to choose a results/cache directory. The first receptor
preparation and a full panel search can take several minutes on a laptop.
These jobs are local to that server session; download the files you need.

## Compare poses

- **Pocket search** uses AutoDock Vina in a box centered on the deposited
  ligand in each receptor. **Template refinement** first aligns a shared
  scaffold onto the co-crystal and then runs Vina local optimization. Small
  shared scaffolds are excluded from template refinement.
- Choose 9GNO (CDK2, A1INI), 9GOP (CDK2–cyclin E1, A1IOI), and/or 9GP3
  (CDK2–cyclin E1, A1IOP). Protein chains are retained. Removed components
  include the co-crystal ligand, water, ions and any other nonprotein
  components. PDBFixer repairs missing heavy atoms and places hydrogens at
  pH 7.4; unresolved residues are not modeled.
- Within each ligand candidate, the ranking favors fewer protein–ligand
  heavy-atom overlaps below 2 Å, then template support (at least 65% of
  candidate heavy atoms mapped and core RMSD at most 2.5 Å), then Vina score.
  The table also shows contacting ligand atoms within 4 Å, the scaffold
  size and its heavy-atom RMSD in the receptor frame, and pocket/template
  RMSD on the same receptor. Method disagreement above 2.5 Å is flagged.
  Overlay the crystallographic ligand directly in the viewer to inspect
  differences. This is a triage heuristic, not a calibrated reliability
  probability or binding-affinity estimate. In particular, scores should
  not be used to choose between different charge states or directly compare
  binding to CDK2 versus CDK2–cyclin E1.

## Export and parameterize

The docked pose exports ligand SDF (with bond order and stereochemistry),
ligand PDB and MOL2 (coordinates), receptor PDB, complex PDB, and docking metrics.
The PDB should not be used by itself to infer ligand chemistry.

For a selected pose, **Parameterize and validate** uses AmberTools to make a
GAFF2 ligand MOL2 with AM1-BCC charges by default, or Gasteiger charges for
a quick exploratory setup. LEaP builds an ff14SB / GAFF2 / TIP3P system with
10 Å padding and neutralizing ions. The ZIP contains the MOL2, SDF and PDB
files, ligand FRCMOD and library, Amber PRMTOP and RST7, serialized OpenMM
system, the restrained-relaxed Amber restart, and a script for further
minimization. OpenMM checks the charge, topology and coordinates, then
rejects a bundle if severe solute overlaps persist after restrained
relaxation. The same open-source 3Dmol.js viewer release is served locally
with its license, so the visualization does not depend on a CDN.

The SDF, MOL2 and PDB files are also structural handoff files for CHARMM
input generation. The Amber parameters are not CHARMM/CGenFF parameters.
For a native CHARMM workflow, generate and validate ligand RTF/PRM with a
CHARMM-compatible parameterizer and prepare the complex in that force field.
MD production, equilibration, and experimental pose validation are outside
the workflow.

## Demonstration

The neutral L3 input docked by both approaches on all three receptors. On
9GP3 the unrestricted pocket pose scored −8.40 kcal/mol with a shared-core
RMSD of 5.61 Å, whereas the template-refined pose scored −5.15 kcal/mol
with a shared-core RMSD of 2.29 Å. Neither had a protein–ligand heavy-atom
overlap below 2 Å. The 7.36 Å difference between the poses shows why both
the score and crystal overlay matter.

A single 9GP3 run accepted both neutral L3 and its imidazolate as separate
candidates, preserving each input's formal charge. The neutral template
pose completed AM1-BCC parameterization and produced a 71,145-atom
solvated system. OpenMM completed restrained initial relaxation and
reloaded the relaxed restart successfully. This demonstration does not
assign the preferred protonation state.
