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
  5. Every mineral gets the web address of its own entry, worked out from what the row already holds:
       materials_project_page   materialsproject.org/materials/<id>, with the id written as a number (see numeric_id below)
       oqmd_page                oqmd.org/materials/composition/<formula>, OQMD's page of that composition, which lists its entries
       oqmd_data                the same entries as OQMD's data service gives them, with every digit of each formation energy

Run:  python3 -I tools/redox/build_computed_sources.py redox/sources/computed_energies_build1.csv redox/computed_energies.csv
"""
import csv
import re
import sys

KJ = 96.485            # kJ/mol per eV
MATCH = "observed structure, space group agrees"


def num(text):
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return v


LETTERS = "abcdefghijklmnopqrstuvwxyz"
LAST_NUMBERED_ID = 3347529            # the Materials Project shows ids up to this one as numbers, later ones in letters


def numeric_id(written):
    """mp-aaaabdic -> mp-19814: the same Materials Project id, as its web pages show it.

    The Materials Project now writes ids in letters: base 26, a = 0 ... z = 25, the leftmost letter counting most, padded
    with a on the left (docs.materialsproject.org, "Identifiers": mp-2026 is mp-aaaaaczy). Ids up to mp-3347529 are still
    shown as numbers on its pages; either way of writing opens the same entry.
    """
    head, _, tail = written.partition("-")
    if not tail or tail.isdigit() or any(ch not in LETTERS for ch in tail):
        return written                                # already a number, or not an id of this kind
    n = 0
    for ch in tail:
        n = n * 26 + LETTERS.index(ch)
    return "%s-%d" % (head, n) if n <= LAST_NUMBERED_ID else written


def plain_formula(formula):
    """Cu6(Cu4Cu2)As4S13 -> Cu12As4S13: the formula with no brackets and whole numbers, as an OQMD address needs it."""
    pos, order = 0, []

    def group(closing):
        nonlocal pos
        atoms = {}
        while pos < len(formula) and formula[pos] != closing:
            if formula[pos] == "(":
                pos += 1
                inner = group(")")
                pos += 1
            else:
                m = re.match(r"[A-Z][a-z]?", formula[pos:])
                if not m:
                    raise ValueError("cannot read the formula " + formula)
                pos += len(m.group(0))
                inner = {m.group(0): 1.0}
                if m.group(0) not in order:
                    order.append(m.group(0))
            m = re.match(r"\d+(\.\d+)?", formula[pos:])
            times = float(m.group(0)) if m else 1.0
            pos += len(m.group(0)) if m else 0
            for element, n in inner.items():
                atoms[element] = atoms.get(element, 0.0) + n * times
        return atoms

    atoms = group(None)
    factor = next(f for f in range(1, 1001) if all(abs(atoms[e] * f - round(atoms[e] * f)) < 1e-9 for e in order))
    return "".join(e + (str(round(atoms[e] * factor)) if round(atoms[e] * factor) != 1 else "") for e in order)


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
            "materials_project_id_numeric": numeric_id(r.get("materials_project_id", "")),
            "materials_project_page": "https://materialsproject.org/materials/" + numeric_id(r.get("materials_project_id", "")),
            "oqmd_page": "" if oq is None else "https://oqmd.org/materials/composition/" + plain_formula(r["formula"]),
            "oqmd_data": "" if oq is None else "https://oqmd.org/oqmdapi/formationenergy?fields=name,entry_id,spacegroup,delta_e&limit=100&composition=" + plain_formula(r["formula"]),
        })
    kept.sort(key=lambda o: o["mineral"])
    cols = ["mineral", "formula", "atoms", "materials_project_id", "materials_project_space_group",
            "materials_project_eV_per_atom", "materials_project_kJ_mol", "oqmd_eV_per_atom", "oqmd_kJ_mol",
            "materials_project_id_numeric", "materials_project_page", "oqmd_page", "oqmd_data"]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        fh.write("# Computed (DFT) formation energies, one column per source, made by tools/redox/build_computed_sources.py. Not typed by hand.\n")
        fh.write("# Materials Project (Jain et al. 2013; release 2026.09.28; CC BY 4.0): the entry matched to the mineral, an observed structure with the\n")
        fh.write("#   mineral's space group; formation_energy_per_atom as the Materials Project publishes it (its own standard corrections included).\n")
        fh.write("# OQMD (Saal et al. 2013; Kirklin et al. 2015; CC BY 4.0): the lowest-energy entry of the same composition when this table was built; not checked against the structure.\n")
        fh.write("# kJ/mol = eV per atom x 96.485 x atoms. 0 K formation energies: no entropy term, so not Gibbs energies at 25 C. No averaging, no correction, no plus-or-minus.\n")
        fh.write("# Where to see each number: materials_project_page opens the mineral's own entry at the Materials Project (materials_project_id_numeric is the id as its pages show it,\n")
        fh.write("#   the same id as materials_project_id written as a number); oqmd_page opens OQMD's page of the composition, whose table lists its entries (OQMD is slow to open, and the\n")
        fh.write("#   number at the top of that page is the lowest energy possible at the composition, which can belong to a mixture of other compounds); oqmd_data gives the same entries as plain data, delta_e being the formation energy in eV per atom.\n")
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(kept)
    print("kept %d minerals with a structure-matched Materials Project entry; %d rows left out" % (len(kept), skipped))
    print("of the kept, %d also have an OQMD value" % sum(1 for o in kept if o["oqmd_kJ_mol"]))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
