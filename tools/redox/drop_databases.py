"""Remove whole databases from the measured values the calculator uses. Nothing else is changed.

Inputs (the earlier build, kept unchanged in redox/sources/):
  measured_library_build1.csv   measured solids the base database (OBIGT) does not list
  base_crosscheck_build1.csv    the values other databases list for OBIGT's own solids
Outputs:
  redox/measured_library.csv, redox/base_crosscheck.csv

Rules:
  1. Every value from a dropped database is removed from the lists of database values (all_values).
  2. A measured solid whose chosen value came from a dropped database, with no other database listing it, is removed.
     (In the earlier build a dropped database was the chosen source only when nothing else listed the solid.)
     If another database also lists it, the script stops: that case needs a rule for choosing a new value.
  3. The counts of databases are recounted. range_low/high are recomputed from the values that remain.
  4. The plus-or-minus columns of the earlier build (assumed values) are not carried over.

Dropped, Zak's decision of 30 Nov 2026: WATEQ4F and MINTEQ (MINTEQA2). Magnetite in both is about 40 kJ/mol more
negative than in every other database (WATEQ4F -1053.4, MINTEQ -1055.3; the eight others -1011.6 to -1014.9).

Run:  python3 -I tools/redox/drop_databases.py redox/sources redox
"""
import csv
import os
import re
import sys

DROP = {"WATEQ4F", "MINTEQ"}
LIB_COLS = ["name", "formula", "dGf_kJ_mol", "database", "databases", "range_low_kJ", "range_high_kJ",
            "evaluated", "conversion", "source_note", "all_values"]
CROSS_COLS = ["mineral", "formula", "dGf_base_kJ_mol", "databases_listing_it", "all_values"]


def values(text):
    out = []
    for part in (text or "").split(";"):
        m = re.match(r"\s*(.+?)\s+(-?\d+(?:\.\d+)?)\s*$", part)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def read(path):
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    notes = [l for l in lines if l.startswith("#")]
    rows = list(csv.DictReader(l for l in lines if not l.startswith("#")))
    return notes, rows


def write(path, notes, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        for n in notes:
            fh.write(n + "\n")
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(src, out):
    note = "# WATEQ4F and MINTEQ values removed by tools/redox/drop_databases.py (30 Nov 2026): magnetite in both is ~40 kJ/mol below every other database. No plus-or-minus columns: none is assumed."

    notes, lib = read(os.path.join(src, "measured_library_build1.csv"))
    kept, removed = [], []
    for r in lib:
        vals = values(r["all_values"])
        left = [(d, g) for d, g in vals if d not in DROP]
        if r["database"] in DROP:
            if left:
                sys.exit("stop: %s was chosen from %s but %s also list it; a rule for the new value is needed" % (r["name"], r["database"], ", ".join(d for d, g in left)))
            removed.append(r["name"])
            continue
        g0 = float(r["dGf_kJ_mol"])
        gs = [float(g) for d, g in left]
        r["all_values"] = "; ".join("%s %s" % (d, g) for d, g in left)
        r["databases"] = str(len(left))
        r["range_low_kJ"] = ("%.2f" % (min(gs) - g0)).replace("-0.00", "0.00")
        r["range_high_kJ"] = ("%.2f" % (max(gs) - g0)).replace("-0.00", "0.00")
        kept.append(r)
    notes = [n for n in notes if "uncertainty" not in n.lower()] + [note]
    write(os.path.join(out, "measured_library.csv"), notes, LIB_COLS, kept)

    cnotes, cross = read(os.path.join(src, "base_crosscheck_build1.csv"))
    for r in cross:
        left = [(d, g) for d, g in values(r["all_values"]) if d not in DROP]
        r["all_values"] = "; ".join("%s %s" % (d, g) for d, g in left)
        r["databases_listing_it"] = str(len(left))
    cnotes = [n for n in cnotes if "uncertainty" not in n.lower()] + [note]
    write(os.path.join(out, "base_crosscheck.csv"), cnotes, CROSS_COLS, cross)

    print("measured library: %d kept, %d removed (listed only by WATEQ4F or MINTEQ)" % (len(kept), len(removed)))
    print("cross-check: %d OBIGT solids, values from WATEQ4F and MINTEQ taken out of their lists" % len(cross))
    with open(os.path.join(src, "removed_with_wateq4f_minteq.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(removed) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
