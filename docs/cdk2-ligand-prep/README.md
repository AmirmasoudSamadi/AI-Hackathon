# CDK2 ligand protonation findings

These notes support the **Ligand prep** workflow for the four compounds in
[the CDK2 task](../../challenge-tasks/CDK2-with-ligands.txt). L1–L4 follow the
input order. pH 7.4 is a provisional screening point. The simulation states
are still open.

## First screen

Dimorphite-DL 2.1.0 returned the original neutral state for each ligand with
both pH endpoints set to 7.4. Over pH 6.4–8.4 it returned 64 distinct candidates
per ligand, with net charges from 0 to +6. It returned no imidazolate for L3 or
L4 in either run. Those outputs do not establish the aqueous populations or
rule out an imidazolate.

## Structures to compare

![L3 and L4 imidazole state comparison with both ring nitrogens highlighted](L3_L4_imidazole_states.png)

The manually constructed comparison states isolate the imidazole question.
For L3, moving H between the ring nitrogens gives symmetry-equivalent neutral
structures. For L4, the ring methyl makes the two neutral tautomers distinct.
For each ligand, C and C2 are two resonance drawings of one imidazolate anion.
RDKit 2025.09.6 was used for the drawings and to check sanitization,
heavy-atom connectivity, stereochemistry, charge, and hydrogen counts.
The [state table](imidazole_states.tsv) preserves the individual drawings and
their provenance.

## Experimental comparison

The [analogue evidence table](pka_evidence.tsv) records values from the
[IUPAC compilation](https://github.com/IUPAC/Dissociation-Constants) for
neutral imidazole N–H loss. It retains the compilation's quality flags.
The reported 2-nitroimidazole pKa of 7.15 is a useful comparison
([original study](https://doi.org/10.1021/jo01027a019)). Its C2 nitro group
differs from the C2 sulfonamide linkage in L3 and L4, so the value does not
bound their pKa. No verified aqueous N–H pKa for a close C2-sulfonyl
imidazole analogue was found in this search. The imidazolium-to-neutral
transition is a separate equilibrium.

## Independent pKa predictions

| Molecule and N–H site | Input atom index | QupKake | MolGpKa via pKasso |
| --- | ---: | ---: | ---: |
| 2-Nitroimidazole control (reported aqueous pKa 7.15) | 7 | 6.755 | 9.224 |
| L2 exocyclic arylamino N–H | 17 | 7.723 | 12.687 |
| L3-A imidazole N–H | 28 | 6.791 | 9.191 |
| L4-A imidazole N–H | 28 | 7.659 | 9.495 |
| L4-B imidazole N–H | 20 | 7.395 | 9.226 |

Each row is the neutral-to-anion transition for the indicated starting
structure. Atom indices are zero-based in each predictor input:
L4-B uses its own SMILES and atom 20 corresponds to N31 in the L4-A
convention. L4-A and L4-B were run separately. The control checks the same
transition in both tools. Its errors were −0.395 and +2.074 pKa units,
respectively. The analogue differs from the ligands, so the control errors
should not be applied as corrections to the ligand predictions.

[QupKake site table](qupkake_sites.tsv) and [raw SDF](qupkake-sdf) are saved
alongside the [MolGpKa site table](molgpka_sites.tsv). QupKake was run from
commit `f7a294e91929e4e4f0a7100ad5cf5a64a34a7d4f` with automatic tautomer
selection off, CPU inference, and native xTB 6.4.1. The Apple Silicon xTB
source build corrected missing commas in the Fortran output format in
`src/optimizer.f90` and used `-O1 -fno-fast-math`. The environment used
PyTorch 2.2.2, PyG 2.4.0, Lightning 2.1.0 and RDKit 2026.03.6.
MolGpKa used pKasso 0.6.5's bundled MolGpKa weights and site detector,
with the pKasso heuristic corrections disabled and without tautomer
optimization. [Reproduction script](run_molgpka.py).

The methods disagree on whether the imidazolate is likely near pH 7.4.
Keep the neutral and anion candidates visible for review. The L2 N17
prediction is also model-dependent. Neither these predictions nor the
free ligand conformer preview establishes the state in CDK2. Final
state selection, receptor alignment, and OpenMM validation are pending.

## Run the Ligand prep tab

Install RDKit and Dimorphite-DL in `cdk2-prep`, and QupKake and its
dependencies in `cdk2-qupkake`. Use the
[QupKake installation instructions](https://github.com/Shualdon/QupKake#installation)
and set `XTBPATH` to your compatible xTB executable. On Apple Silicon the
bundled Linux binary will not run.

From the repository root:

```bash
LIGAND_PYTHON=/path/to/cdk2-prep/bin/python QUPKAKE_PYTHON=/path/to/cdk2-qupkake/bin/python XTBPATH=/path/to/xtb python3 app/server.py
```

Open [Ligand prep](http://localhost:8000/#ligand). Paste one ligand SMILES,
including any intended charges and stereochemistry, or load an optional
CDK2 example. Dimorphite-DL takes a pH window and lists candidate structures.
QupKake lists pKa predictions and uses the target pH to estimate proton gain
or loss for each site in a two-state approximation. Changing pH updates the
estimates without rerunning QupKake. Click a row to highlight its atom on the
starting structure. To inspect a comparison anion, paste its SMILES from
the state table and click **Preview input**. MMFF94, MMFF94s and UFF relax isolated conformer geometry for the
3D view and SDF export. The SDF contains coordinates, not OpenMM parameters.

[Docking and simulation export instructions](DOCKING.md)
