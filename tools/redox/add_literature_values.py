"""Add measured formation energies taken from single published papers to the measured values the calculator uses.

Inputs:
  redox/sources/literature_values.csv   one row per value, typed from the paper the row names
  redox/measured_library.csv            the measured library, as drop_databases.py leaves it
Output:
  redox/measured_library.csv            the same library with the paper rows added

Rules:
  1. No row already in the library is changed or removed. Where a database lists the same mineral at another
     composition, both stay: the calculator then has several entries under the name and uses the one nearest the
     mineral's ideal formula (oneFor in redox/minerals.js); the page lets the others be picked.
  2. A paper row is copied as typed, with no conversion. Its "evaluated" column is set to "paper" and its source is
     the paper's short name, so the page can say the value comes from a single paper and not from a database.
  3. Every row is checked before anything is written, and a failed check stops the script:
       - the formula must read;
       - no database row, and no other paper row, may already list the same mineral at the same composition;
       - where the row gives the heat of formation and the entropy, the Gibbs energy is recomputed from them,
         dG = dH - T (S - sum of the elements' entropies), and must agree with the typed one within TOLERANCE.
         That is the paper's own arithmetic, used here only to catch a typing slip.
  4. Running the script again replaces the rows it added before.

Run (after drop_databases.py, which rebuilds the library from the earlier build and so leaves the paper rows out):
  python3 -I tools/redox/add_literature_values.py redox/sources/literature_values.csv redox/measured_library.csv
"""
import csv
import re
import sys
from collections import defaultdict

T = 298.15                  # K
TOLERANCE = 1.5             # kJ/mol allowed between the typed Gibbs energy and the one recomputed from dH and S
MARK = "paper"              # the "evaluated" column of the rows added here
NOTE = ("# Values from single published papers (evaluated = paper) added by tools/redox/add_literature_values.py "
        "from redox/sources/literature_values.csv. No database row is changed.")
LIB_COLS = ["name", "formula", "dGf_kJ_mol", "database", "databases", "range_low_kJ", "range_high_kJ",
            "evaluated", "conversion", "source_note", "all_values"]
NEEDED = ["mineral", "formula", "dGf_kJ_mol", "source", "citation", "where_in_paper", "how_obtained"]

# Entropies of the elements in their reference states at 25 C, J/(K mol) per mole of atoms, from Robie & Hemingway
# (1995, USGS Bulletin 2131), the set most mineral papers use. TOLERANCE allows for the rounding of the printed
# values and for papers that use the CODATA set instead (calcium 41.59 there, against 42.90 here).
ELEMENT_S = {"H": 130.68 / 2, "O": 205.15 / 2, "Si": 18.81, "Al": 28.30, "Mg": 32.67, "Ca": 42.90,
             "Na": 51.46, "K": 64.67, "Fe": 27.09}


def atoms(formula):
    """Atoms in a formula such as Ca2(Mg3Fe2)Si8O22(OH)2. Raises ValueError on anything it cannot read."""
    f = formula.strip().replace(" ", "")
    out = defaultdict(float)

    def piece(text, mult):
        i = 0
        while i < len(text):
            if text[i] == "(":
                depth, k = 1, i + 1
                while depth and k < len(text):
                    depth += {"(": 1, ")": -1}.get(text[k], 0)
                    k += 1
                if depth:
                    raise ValueError(formula)
                m = re.match(r"\d*\.?\d+", text[k:])
                piece(text[i + 1:k - 1], mult * (float(m.group()) if m else 1.0))
                i = k + (len(m.group()) if m else 0)
            else:
                m = re.match(r"([A-Z][a-z]?)(\d*\.?\d*)", text[i:])
                if not m:
                    raise ValueError(formula)
                out[m.group(1)] += mult * (float(m.group(2)) if m.group(2) else 1.0)
                i += m.end()

    for part in re.split(r"[*:·]", f):
        if part:
            m = re.match(r"(\d*\.?\d+)(?=[A-Z(])", part)
            piece(part[len(m.group(1)):] if m else part, float(m.group(1)) if m else 1.0)
    if not out:
        raise ValueError(formula)
    return dict(out)


def same(a, b):
    """True when two compositions are the same formula: every atom fraction equal."""
    na, nb = sum(a.values()), sum(b.values())
    return all(abs(a.get(e, 0.0) / na - b.get(e, 0.0) / nb) < 1e-4 for e in set(a) | set(b))


def number(text, column, where):
    try:
        return float(text)
    except (TypeError, ValueError):
        sys.exit("stop: %s: %s is not a number (%r)" % (where, column, text))


def read_library(path):
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    notes = [l for l in lines if l.startswith("#")]
    rows = list(csv.DictReader(l for l in lines if l and not l.startswith("#")))
    return notes, rows


def write_library(path, notes, rows):            # written the way drop_databases.py writes it, so untouched rows stay byte for byte
    with open(path, "w", newline="", encoding="utf-8") as fh:
        for n in notes:
            fh.write(n + "\n")
        w = csv.DictWriter(fh, fieldnames=LIB_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(src, lib_path):
    with open(src, encoding="utf-8-sig") as fh:
        typed = list(csv.DictReader(l for l in fh.read().splitlines() if l.strip() and not l.startswith("#")))
    notes, lib = read_library(lib_path)
    replaced = sum(1 for r in lib if r["evaluated"] == MARK)
    lib = [r for r in lib if r["evaluated"] != MARK]

    new = []
    for i, raw in enumerate(typed, 1):
        where = "row %d of %s" % (i, src)
        r = {k: (v or "").strip() for k, v in raw.items() if k}
        for k in NEEDED:
            if not r.get(k):
                sys.exit("stop: %s has nothing under %s" % (where, k))
        name, formula = r["mineral"], r["formula"]
        try:
            comp = atoms(formula)
        except ValueError:
            sys.exit("stop: %s: the formula %s could not be read" % (where, formula))
        g = number(r["dGf_kJ_mol"], "dGf_kJ_mol", where)
        print("%s  %s  %s kJ/mol  (%s, %s)" % (name, formula, r["dGf_kJ_mol"], r["source"], r["where_in_paper"]))

        for o in lib + new:                       # the same mineral at the same composition must not be listed twice
            if o["name"].lower() != name.lower():
                continue
            try:
                twin = same(atoms(o["formula"]), comp)
            except ValueError:
                twin = False
            if twin:
                sys.exit("stop: %s: %s already lists %s as %s; decide which value is used" % (where, o["database"], name, o["formula"]))
            if o["evaluated"] != MARK:
                print("    already under this name, left as it is: %s  %s  %s" % (o["database"], o["formula"], o["dGf_kJ_mol"]))

        if r.get("dHf_kJ_mol") and r.get("S_J_K_mol"):            # the paper's own arithmetic, to catch a typing slip
            unknown = sorted(e for e in comp if e not in ELEMENT_S)
            if unknown:
                print("    not checked against dH and S: this script has no element entropy for %s" % ", ".join(unknown))
            else:
                h = number(r["dHf_kJ_mol"], "dHf_kJ_mol", where)
                s = number(r["S_J_K_mol"], "S_J_K_mol", where)
                # ## dG = dH - T * (S of the mineral - sum of S of its elements)
                again = h - T * (s - sum(ELEMENT_S[e] * n for e, n in comp.items())) / 1000.0
                print("    check: dH - T dS = %.1f kJ/mol, %+.1f from the typed value" % (again, again - g))
                if abs(again - g) > TOLERANCE:
                    sys.exit("stop: %s: the Gibbs energy does not follow from the heat of formation and entropy typed beside it" % where)
        else:
            print("    not checked against dH and S: the row does not give both")

        unc = r.get("dGf_uncertainty_kJ_mol", "")
        conversion = "formation energy as listed in its %s%s; %s%s" % (
            r["where_in_paper"], ", ± %s kJ/mol there" % unc if unc else "", r["how_obtained"],
            "; flag: %s" % r["flag"] if r.get("flag") else "")
        new.append({"name": name, "formula": formula, "dGf_kJ_mol": r["dGf_kJ_mol"], "database": r["source"],
                    "databases": "1", "range_low_kJ": "0.00", "range_high_kJ": "0.00", "evaluated": MARK,
                    "conversion": conversion, "source_note": r["citation"],
                    "all_values": "%s %s" % (r["source"], r["dGf_kJ_mol"])})

    for row in new:                               # beside the mineral's other entries, or in alphabetical place
        at = None
        for k, o in enumerate(lib):
            if o["name"].lower() == row["name"].lower():
                at = k + 1
        if at is None:
            at = next((k for k, o in enumerate(lib) if o["name"].lower() > row["name"].lower()), len(lib))
        lib.insert(at, row)

    if NOTE not in notes:
        notes.append(NOTE)
    write_library(lib_path, notes, lib)
    print("measured library: %d rows, %d of them from single papers (%d from an earlier run replaced)" % (len(lib), len(new), replaced))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
