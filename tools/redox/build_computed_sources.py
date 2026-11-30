"""Build redox/computed_energies.csv: computed (DFT) formation energies, one column per source, nothing adjusted.

Input:  redox/sources/computed_energies_build1.csv (the earlier build). Only its raw columns are read:
          materials_project_eV_per_atom   formation energy of the Materials Project entry matched to the mineral,
                                          as the Materials Project publishes it (formation_energy_per_atom)
          materials_project_id, materials_project_space_group, structure_match
          oqmd_eV_per_atom                OQMD formation energy for this composition (lowest-energy entry; no structure check)
          atoms                           atoms in the mineral's formula
        Its fitted corrections, entropy terms, hull substitutions, clamping, averages and plus-or-minus are NOT read.

Rules:
  1. A mineral is listed only if its Materials Project entry is an observed structure whose space group agrees with the
     mineral's (structure_match = "observed structure, space group agrees").
  2. Each source is converted on its own:  kJ/mol = eV per atom x 96.485 x atoms.  No averaging, no correction.
  3. These are 0 K formation energies. No entropy term is added, so they are not Gibbs energies at 25 C.
  4. No plus-or-minus is given. Where both sources exist, both are listed and the user chooses.

Run:  python3 -I tools/redox/build_computed_sources.py redox/sources/computed_energies_build1.csv redox/computed_energies.csv
"""
import csv
import sys

KJ = 96.485            # kJ/mol per eV
MATCH = "observed structure, space group agrees"


def num(text):
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return v


def main(src, out):
    with open(src, encoding="utf-8") as fh:
        rows = list(csv.DictReader(line for line in fh if not line.startswith("#")))
    kept, skipped = [], 0
    for r in rows:
        if r.get("structure_match") != MATCH:
            skipped += 1
            continue
        atoms, mp, oq = num(r.get("atoms")), num(r.get("materials_project_eV_per_atom")), num(r.get("oqmd_eV_per_atom"))
        if atoms is None or mp is None:
            skipped += 1
            continue
        kept.append({
            "mineral": r["mineral"], "formula": r["formula"], "atoms": r["atoms"],
            "materials_project_id": r.get("materials_project_id", ""),
            "materials_project_space_group": r.get("materials_project_space_group", ""),
            "materials_project_eV_per_atom": r["materials_project_eV_per_atom"],
            "materials_project_kJ_mol": "%.1f" % (mp * KJ * atoms),
            "oqmd_eV_per_atom": "" if oq is None else r["oqmd_eV_per_atom"],
            "oqmd_kJ_mol": "" if oq is None else "%.1f" % (oq * KJ * atoms),
        })
    kept.sort(key=lambda o: o["mineral"])
    cols = ["mineral", "formula", "atoms", "materials_project_id", "materials_project_space_group",
            "materials_project_eV_per_atom", "materials_project_kJ_mol", "oqmd_eV_per_atom", "oqmd_kJ_mol"]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        fh.write("# Computed (DFT) formation energies, one column per source, made by tools/redox/build_computed_sources.py. Not typed by hand.\n")
        fh.write("# Materials Project (Jain et al. 2013; release 2026.09.28; CC BY 4.0): the entry matched to the mineral, an observed structure with the\n")
        fh.write("#   mineral's space group; formation_energy_per_atom as the Materials Project publishes it (its own standard corrections included).\n")
        fh.write("# OQMD (Saal et al. 2013; Kirklin et al. 2015; CC BY 4.0): the lowest-energy entry of the same composition; not checked against the structure.\n")
        fh.write("# kJ/mol = eV per atom x 96.485 x atoms. 0 K formation energies: no entropy term, so not Gibbs energies at 25 C. No averaging, no correction, no plus-or-minus.\n")
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(kept)
    print("kept %d minerals with a structure-matched Materials Project entry; %d rows left out" % (len(kept), skipped))
    print("of the kept, %d also have an OQMD value" % sum(1 for o in kept if o["oqmd_kJ_mol"]))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
