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

The next check is an independent site-specific prediction, keeping the two
L4 neutral tautomers separate. Final state selection and OpenMM validation
are pending.
