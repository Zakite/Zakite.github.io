"""Compare each database's formation energies with the critically evaluated databases, solid by solid.

This is the check behind the decision to drop WATEQ4F and MINTEQ (tools/redox/drop_databases.py).

Inputs (the earlier build, kept unchanged in redox/sources/):
  measured_library_build1.csv   measured solids the base database (OBIGT) does not list
  base_crosscheck_build1.csv    the values other databases list for OBIGT's own solids
Each row lists the value every database gives for one solid (column all_values).

What it reports:
  1. For every database: on the solids it shares with an evaluated database, how far its value sits from the
     median of the evaluated databases (the database itself left out of that median).
  2. For the databases named on the command line: the same offset for their iron minerals, in total and per iron atom.

Nothing is fitted and nothing is changed: the script only subtracts listed values.

Run:  python3 -I tools/redox/compare_databases.py redox/sources WATEQ4F MINTEQ LLNL
"""
import csv
import os
import re
import statistics as st
import sys
from collections import defaultdict

EVALUATED = ["OBIGT", "Thermoddem", "ThermoChimie", "SUPCRTBL", "MINES16", "AQ17"]      # the reference set
SIMPLE_IRON = {"Fe", "O", "H", "S", "C"}                                               # iron oxides, sulfides, carbonate, sulfates


def atoms(formula):
    """Atoms in a formula such as Fe3O4, FeSO4*7H2O or Fe2(SO4)3. Raises ValueError on anything it cannot read."""
    f = re.sub(r"\((cr|s|am|aq|g|l|alpha|beta|gamma|d|c)\)\s*$", "", formula.strip(), flags=re.I).replace(" ", "")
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
    return dict(out)


def listed(text):
    out = {}
    for part in (text or "").split(";"):
        m = re.match(r"\s*(.+?)\s+(-?\d+(?:\.\d+)?)\s*$", part)
        if m:
            out[m.group(1)] = float(m.group(2))
    return out


def solids(path, name_col):
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(line for line in fh if not line.startswith("#")):
            vals = listed(r.get("all_values"))
            if vals:
                yield r[name_col], r["formula"], vals


def main(src, test):
    rows = list(solids(os.path.join(src, "measured_library_build1.csv"), "name")) + \
           list(solids(os.path.join(src, "base_crosscheck_build1.csv"), "mineral"))
    offsets = defaultdict(list)
    for name, formula, vals in rows:
        for db, g in vals.items():
            ref = [vals[e] for e in EVALUATED if e in vals and e != db]
            if ref:
                # offset = this database's value minus the median of the evaluated databases
                offsets[db].append((name, formula, g - st.median(ref)))
    print("Solids with listed values: %d. Reference: median of %s (the database itself left out)." % (len(rows), ", ".join(EVALUATED)))
    print("\n1. Every database against that reference, kJ/mol")
    print("%-13s %7s %10s %12s %12s" % ("database", "solids", "median", "over 10 off", "over 25 off"))
    for db in sorted(offsets, key=lambda d: -sum(abs(x[2]) > 25 for x in offsets[d]) / len(offsets[d])):
        o = [x[2] for x in offsets[db]]
        print("%-13s %7d %+10.2f %11.0f%% %11.0f%%" % (db, len(o), st.median(o),
              100.0 * sum(abs(x) > 10 for x in o) / len(o), 100.0 * sum(abs(x) > 25 for x in o) / len(o)))
    print("\n2. Iron minerals (only Fe with O, H, S, C), offset from the same reference, kJ/mol")
    for db in test:
        print("\n   %s" % db)
        print("   %-22s %-12s %5s %9s %9s" % ("solid", "formula", "Fe", "offset", "per Fe"))
        for name, formula, off in sorted(offsets.get(db, [])):
            try:
                c = atoms(formula)
            except ValueError:
                continue
            if c.get("Fe", 0) > 0 and set(c) <= SIMPLE_IRON:
                print("   %-22s %-12s %5g %+9.2f %+9.2f" % (name[:22], formula[:12], c["Fe"], off, off / c["Fe"]))
    for name, formula, vals in rows:
        if name == "magnetite":
            print("\n3. Magnetite, every database, kJ/mol: " + "; ".join("%s %.2f" % (d, g) for d, g in vals.items()))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:] or ["WATEQ4F", "MINTEQ"])
