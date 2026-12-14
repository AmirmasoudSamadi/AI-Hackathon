import csv
import sys
from pathlib import Path

from rdkit import Chem
from pkasso.predict_pka import MolgpkaPredictor

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
from ligand_api import catalog

names = {"L1-input": "L1", "L2-input": "L2", "L3-A": "L3-A", "L4-A": "L4-A", "L4-B": "L4-B"}
inputs = [("2-nitroimidazole", "O=[N+]([O-])c1ncc[nH]1")]
inputs += [(names[item["id"]], item["smiles"]) for item in catalog() if item["id"] in names]

with open(sys.argv[1] if len(sys.argv) > 1 else "molgpka_sites.tsv", "w", newline="") as output:
    writer = csv.writer(output, delimiter="\t", lineterminator="\n")
    writer.writerow(["molecule", "input_atom_idx", "element", "transition", "predicted_micro_pKa"])
    for name, smiles in inputs:
        mol = Chem.MolFromSmiles(smiles)
        for atom in mol.GetAtoms():
            atom.SetAtomMapNum(atom.GetIdx() + 1)
        predictor = MolgpkaPredictor(mol)
        predictor.corrections = False
        for label, predictions in (("neutral to anion", predictor.pred_acid()),
                                   ("neutral to cation", predictor.pred_base())):
            for atom_map, value in sorted(predictions.items()):
                atom = mol.GetAtomWithIdx(atom_map - 1)
                writer.writerow([name, atom.GetIdx(), atom.GetSymbol(), label, f"{float(value):.3f}"])
        output.flush()
        print(name, flush=True)
