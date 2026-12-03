"""Build redox/entry_links.csv: where each measured number of the calculator literally is, in its database's own file.

For every entry of the reaction database (redox/obigt_thermo.csv) and of the measured library
(redox/measured_library.csv), this script opens the database's own published file, at one fixed version of it,
finds the same entry there, and writes down:
    the name the database lists it under,
    the number as the database writes it (in the database's own unit and scale),
    the file and the line of the entry,
    a web address that opens that file at that line.

The number a mineral's answer uses gets a line only when BOTH its name and its number are found in the database's file
(column matched_by: "name and number").

The values of the OTHER databases, which the calculator only lists beside the answer (redox/base_crosscheck.csv, and the
all_values column of the library), are looked up too. For them the calculator's files keep only the formation energy in
kJ/mol, so the match is stated as it is (column matched_by):
    "name and number"      a database that lists formation energies: its entry of that name lists that number
    "formula and number"   the same, but the database lists the compound under another name: taken only if exactly one
                           of its entries has both that number and the same atoms in its formula
    "name"                 a database that lists log K (Thermoddem, ThermoChimie, LLNL): its entry of that name. The number
                           there is a log K, which cannot be compared with a formation energy at a glance.
Where none of these holds, no line is written.

Nothing here is typed by hand, and no value of the calculator is changed: this file only says where to look.

The database files (each at a fixed version, so the lines never move):
    OBIGT and SUPCRT92          github.com/jedick/CHNOSZ           the version named at the top of obigt_thermo.csv
    Thermoddem, LLNL,           github.com/phreeqc-dev/phreeqc3    the PHREEQC program's own database folder
      ThermoChimie                                                 (the repository was called usgs-coupled/phreeqc3 before)
    SUPCRT16, SUPCRTBL,         github.com/allanleal/reaktoro      the database files shipped with Reaktoro
      AQ17, HERACLES, MINES16                                      (the repository was called reaktoro/reaktoro before)

The address opens the file on GitHub with the lines of the entry marked, from its name down to its number.
GitHub does not show a file as large as the HERACLES one (2.8 MB), so for HERACLES the address opens the plain file
itself and the browser jumps to the entry (a "text fragment" link, which current browsers follow; checked in Chrome.
A browser that does not follow it opens the file at its top, and the line number says where to look).

Run (from the folder of the site):
    python3 -I tools/redox/build_entry_links.py
The database files are downloaded once into a temporary folder (about 10 MB). To use files already on disk:
    python3 -I tools/redox/build_entry_links.py --cache <folder>
where <folder> holds them as <folder>/<owner>/<repository>/<version>/<path in the repository>.
"""
import csv
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.normpath(os.path.join(HERE, "..", ".."))
OBIGT_CSV = os.path.join(SITE, "redox", "obigt_thermo.csv")
LIBRARY_CSV = os.path.join(SITE, "redox", "measured_library.csv")
CROSS_CSV = os.path.join(SITE, "redox", "base_crosscheck.csv")
OUT_CSV = os.path.join(SITE, "redox", "entry_links.csv")

CHNOSZ = "jedick/CHNOSZ"                      # its version is read from the top of obigt_thermo.csv
PHREEQC = ("phreeqc-dev/phreeqc3", "5cf6b6e0af74807dc08df6d113388ba5bc40cf83")
REAKTORO = ("allanleal/reaktoro", "f587235e692b7168faa272c8892a4c079a1f7dd9")
TOO_LARGE_FOR_GITHUB = {"embedded/databases/thermofun/heracles-thermofun.json"}      # GitHub shows files of 1.1 MB, not this one of 2.8 MB

# database -> (repository, version, path of its file, how the file is written)
LIBRARY_SOURCES = {
    "Thermoddem": PHREEQC + ("database/PHREEQC_ThermoddemV1.10_15Dec2020.dat", "phreeqc"),
    "LLNL": PHREEQC + ("database/llnl.dat", "phreeqc"),
    "ThermoChimie": PHREEQC + ("database/OtherDatabases/thermochemie/ThermoChimie_PhreeqC_SIT_oxygen_v10a.dat", "phreeqc"),
    "SUPCRT16": REAKTORO + ("embedded/databases/reaktoro/supcrt16.yaml", "reaktoro"),
    "SUPCRTBL": REAKTORO + ("embedded/databases/reaktoro/supcrtbl.yaml", "reaktoro"),
    "AQ17": REAKTORO + ("embedded/databases/thermofun/aq17-thermofun.json", "thermofun"),
    "HERACLES": REAKTORO + ("embedded/databases/thermofun/heracles-thermofun.json", "thermofun"),
    "MINES16": REAKTORO + ("embedded/databases/thermofun/mines16-thermofun.json", "thermofun"),
    "SUPCRT92": (CHNOSZ, None, "inst/extdata/OBIGT/SUPCRT92.csv", "obigt"),
}

# Minerals that the library names by their mineral name while the database lists the compound.
# Each pair is used only if the number also agrees (the log K written in the library row).
LISTED_UNDER = {
    ("ThermoChimie", "Whewellite"): "Ca(Ox):H2O(s)",
    ("ThermoChimie", "Weddellite"): "Ca(Ox):2H2O(s)",
    ("ThermoChimie", "Caoxite"): "Ca(Ox):3H2O(s)",
    ("ThermoChimie", "Earlandite"): "Ca3(Cit)2:4H2O(s)",
}

CAL = 4.184                                   # joules in one calorie, as OBIGT uses it
COLUMNS = ["data_file", "database", "name", "formula", "state", "listed_as", "number_listed", "matched_by", "published_with", "source_file", "line", "address"]
PUBLISHED_WITH = {CHNOSZ: "CHNOSZ", PHREEQC[0]: "PHREEQC", REAKTORO[0]: "Reaktoro"}      # whose distribution the file is taken from


# ---------------------------------------------------------------------------------------------------------------
# Getting the files
# ---------------------------------------------------------------------------------------------------------------
def fetch(cache, repository, version, path):
    """The text of one database file at one version: from the cache folder, or downloaded into it."""
    local = os.path.join(cache, *repository.split("/"), version, *path.split("/"))
    if not os.path.exists(local):
        url = "https://raw.githubusercontent.com/%s/%s/%s" % (repository, version, urllib.parse.quote(path))
        print("downloading", url)
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as reply:
            data = reply.read()
        with open(local, "wb") as fh:
            fh.write(data)
    with open(local, "rb") as fh:
        return fh.read().decode("utf-8-sig", "replace")


def address(repository, version, path, entry):
    """The web address that opens the file at the entry: its lines marked on GitHub, or, for a file GitHub does not show, the plain file at the entry."""
    if path in TOO_LARGE_FOR_GITHUB:
        return "https://raw.githubusercontent.com/%s/%s/%s%s" % (repository, version, urllib.parse.quote(path), entry.get("jump", ""))
    lines = "#L%d" % entry["line"] + ("-L%d" % entry["last"] if entry["last"] != entry["line"] else "")
    return "https://github.com/%s/blob/%s/%s?plain=1%s" % (repository, version, urllib.parse.quote(path), lines)


def text_fragment(text, start, end, line):
    """The ending of an address that makes a browser jump to the words start ... end of a plain text file and mark them.

    Browsers look for the first place where the words occur, without minding capitals, so the ending is given only
    if that first place is the line wanted. Otherwise "" (the address then opens the file at its top).
    """
    at = text.lower().find(start.lower())
    if at < 0 or text.count("\n", 0, at) + 1 != line:
        return ""
    quote = lambda t: urllib.parse.quote(t, safe="").replace("-", "%2D")
    return "#:~:text=%s,%s" % (quote(start), quote(end))


def rows_of(path):
    """The rows of one of the calculator's own data files (lines starting with # are notes)."""
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(line for line in fh if not line.startswith("#")))


def atoms_of(formula):
    """The atoms of a formula as {element: how many}, or None if it cannot be read.

    Reads brackets, decimals (Na.96 or Na0.96), water written after * or : (CaSO4*2H2O), and skips what ThermoFun files
    add to a formula: the valence between bars (Fe|3|2O3) and the @ of a dissolved species. Used only to check that two
    databases mean the same compound; a formula it cannot read simply gives no match.
    """
    text = re.sub(r"\|[^|]*\|", "", formula).replace("@", "").strip()
    total = {}
    for part in re.split(r"[*:]", text):
        m = re.match(r"^(\d+(?:\.\d+)?|\.\d+)?(.*)$", part)              # 2H2O: two waters
        times, body, pos = float(m.group(1)) if m.group(1) else 1.0, m.group(2), 0

        def group(closing):
            nonlocal pos
            atoms = {}
            while pos < len(body) and body[pos] != closing:
                if body[pos] in "([":
                    close = ")" if body[pos] == "(" else "]"
                    pos += 1
                    inner = group(close)
                    if pos >= len(body):
                        raise ValueError(formula)
                    pos += 1
                else:
                    e = re.match(r"[A-Z][a-z]?", body[pos:])
                    if not e:
                        raise ValueError(formula)
                    pos += len(e.group(0))
                    inner = {e.group(0): 1.0}
                n = re.match(r"\d+(?:\.\d+)?|\.\d+", body[pos:])
                k = float(n.group(0)) if n else 1.0
                pos += len(n.group(0)) if n else 0
                for element, count in inner.items():
                    atoms[element] = atoms.get(element, 0.0) + count * k
            return atoms

        try:
            atoms = group(None)
        except ValueError:
            return None
        if pos != len(body) or not atoms:
            return None
        for element, count in atoms.items():
            total[element] = total.get(element, 0.0) + count * times
    return total or None


def same_atoms(a, b):
    return a is not None and b is not None and set(a) == set(b) and all(abs(a[e] - b[e]) < 1e-6 for e in a)


# ---------------------------------------------------------------------------------------------------------------
# Reading each kind of database file. Every reader returns {name: [entry, ...]}, an entry being
#   {"line": line of the name, "last": line of the number, "value": the number, "text": the number as written}
# ---------------------------------------------------------------------------------------------------------------
# The words that start a new block of a PHREEQC database file (a phase can be named UC or CO, so the words are listed).
PHREEQC_BLOCK = re.compile(
    r"^(?:PHASES|SOLUTION_MASTER_SPECIES|SOLUTION_SPECIES|EXCHANGE_MASTER_SPECIES|EXCHANGE_SPECIES|SURFACE_MASTER_SPECIES|"
    r"SURFACE_SPECIES|RATES|END|NAMED_EXPRESSIONS|LLNL_AQUEOUS_MODEL_PARAMETERS|PITZER|SIT|GAS_BINARY_PARAMETERS|MEAN_GAMMAS|"
    r"SELECTED_OUTPUT|USER_PUNCH|TITLE|CALCULATE_VALUES|ISOTOPES|ISOTOPE_RATIOS|ISOTOPE_ALPHAS|KNOBS|PRINT)(\s|$)")
PHREEQC_OPTION = re.compile(r"^(log_k|delta_h|analytic|T_c|P_c|Omega|Vm|gamma|erm_ddl|dw|llnl_gamma|co2_llnl_gamma|no_check|"
                            r"mole_balance|add_logk|add_log_k)\b", re.I)
PHREEQC_LOGK = re.compile(r"^-?(log_?k)\s+(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", re.I)


def read_phreeqc(text):
    """Solids of a PHREEQC database file: each is a name line, then its dissolution reaction, then log_k."""
    lines = text.replace("\r\n", "\n").split("\n")
    bare = [re.sub(r"#.*$", "", l).rstrip() for l in lines]            # the lines without their comments
    out, inside, i, n = {}, False, 0, len(lines)
    while i < n:
        s = bare[i].strip()
        if PHREEQC_BLOCK.match(bare[i]) and "=" not in s:
            inside = s.split()[0] == "PHASES"
            i += 1
            continue
        if inside and s and "=" not in s and not s.startswith("-") and not PHREEQC_OPTION.match(s):
            j = i + 1
            while j < n and not bare[j].strip():
                j += 1
            if j < n and "=" in bare[j]:                               # a name line followed by its reaction
                k, found = j + 1, None
                while k < n:
                    t = bare[k].strip()
                    if PHREEQC_BLOCK.match(bare[k]) and "=" not in t:
                        break
                    m = PHREEQC_LOGK.match(t)
                    if m:
                        found = (k + 1, m.group(2))
                        break
                    if t and "=" not in t and not t.startswith("-") and not PHREEQC_OPTION.match(t) and k + 1 < n and "=" in bare[k + 1]:
                        break                                          # the next solid began before any log_k
                    k += 1
                reaction = " ".join(bare[j].split())
                out.setdefault(s, []).append({
                    "line": i + 1, "last": found[0] if found else j + 1,
                    "value": float(found[1]) if found else None,
                    "text": ("log_k %s for %s" % (found[1], reaction)) if found else "",
                })
                i = j + 1
                continue
        i += 1
    return out


def read_reaktoro(text):
    """Species of a Reaktoro database file: a name at two spaces, then Name:, ..., Gf: (J/mol)."""
    out, name, first, atoms = {}, None, 0, None
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if re.match(r"^  \S.*:\s*$", line):
            name, first, atoms = None, number, None
            continue
        m = re.match(r"^    Name: (.*\S)\s*$", line)
        if m:
            name, atoms = m.group(1), None
            continue
        m = re.match(r"^    Elements: (.*\S)\s*$", line)                # "1:Fe 1:Si 3:O"
        if m:
            atoms = {part.split(":")[1]: float(part.split(":")[0]) for part in m.group(1).split()}
            continue
        m = re.match(r"^\s+Gf: (\S+)\s*$", line)
        if m and name is not None:
            out.setdefault(name, []).append({"line": first, "last": number, "value": float(m.group(1)), "text": "Gf: %s J/mol" % m.group(1), "atoms": atoms})
            name = None
    return out


def read_thermofun(text):
    """Substances of a ThermoFun database file: "symbol": ..., then "sm_gibbs_energy": {"values": [number ...  (J/mol)."""
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    out, name, first, formula, i = {}, None, 0, "", 0
    while i < len(lines):
        m = re.match(r'^      "symbol": "(.*)",?\s*$', lines[i])
        f = re.match(r'^      "formula": "(.*)",?\s*$', lines[i])
        if m:
            name, first, formula = m.group(1), i + 1, ""
        elif f:
            formula = f.group(1)
        elif name is not None and re.match(r'^      "sm_gibbs_energy": \{\s*$', lines[i]):
            j = i + 1
            while not re.match(r"^      \}", lines[j]) and '"values"' not in lines[j]:      # up to the end of this block, not beyond
                j += 1
            if '"values"' in lines[j]:                                 # one entry of HERACLES has units but no value
                written = lines[j + 1].strip().rstrip(",")
                out.setdefault(name, []).append({"line": first, "last": j + 2, "value": float(written), "text": "sm_gibbs_energy: %s J/mol" % written,
                                                 "jump": text_fragment(text, '"symbol": "%s"' % name, written, first), "atoms": atoms_of(formula)})
            name = None
        i += 1
    # the same file read as a whole, to be sure that reading it line by line missed nothing and misread nothing
    whole = {}
    for sub in json.loads(text)["substances"]:
        if "values" in sub.get("sm_gibbs_energy", {}):                 # a few substances have no Gibbs energy listed
            whole.setdefault(sub["symbol"], []).append(float(sub["sm_gibbs_energy"]["values"][0]))
    if whole != {k: [e["value"] for e in v] for k, v in out.items()}:
        raise SystemExit("a ThermoFun file was not read the same way line by line and as a whole; nothing written")
    return out


def read_obigt(text, berman):
    """Entries of one of OBIGT's own files. OBIGT files: G in cal/mol or J/mol (column E_units). Berman files: GfPrTr in J/mol."""
    lines = text.replace("\r\n", "\n").split("\n")
    head = next(csv.reader([lines[0]]))
    out = {}
    for number, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        f = next(csv.reader([line]))
        if len(f) < len(head):
            continue
        r = dict(zip(head, f))
        written, unit = (r["GfPrTr"], "J") if berman else (r["G"], r["E_units"])
        try:
            value = float(written)
        except ValueError:
            continue                                                   # no Gibbs energy listed for this entry
        if unit not in ("J", "cal"):
            continue
        out.setdefault(r["name"], []).append({
            "line": number, "last": number, "value": value * (CAL if unit == "cal" else 1.0),
            "text": "%s: %s %s/mol" % ("GfPrTr" if berman else "G", written, unit),
            "state": "" if berman else r["state"], "formula": "" if berman else r["formula"],
            "atoms": None if berman else atoms_of(r["formula"]),
        })
    return out


READERS = {"phreeqc": read_phreeqc, "reaktoro": read_reaktoro, "thermofun": read_thermofun}


# ---------------------------------------------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------------------------------------------
def decimals(written):
    return len(written.split(".")[1]) if "." in written else 0


def agrees(value, written):
    """Is the database's number the one the calculator's file shows, at the decimals the calculator's file shows?"""
    return abs(value - float(written)) <= 0.5 * 10 ** -decimals(written) + 1e-9


def letters(name):
    """A name without capitals, spaces or punctuation, to compare names across databases: "albite,low" and "Albite(low)" are one name."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def values_listed(text):
    """"Thermoddem -1012.60; LLNL -1014.93" as [(database, number as written)]."""
    found = []
    for part in text.split(";"):
        m = re.match(r"^\s*(.+?)\s+(-?\d+(?:\.\d+)?)\s*$", part)
        if m:
            found.append((m.group(1), m.group(2)))
    return found


def main(cache):
    with open(OBIGT_CSV, encoding="utf-8") as fh:
        m = re.search(r"commit ([0-9a-f]{40})", fh.read(4000))
    if not m:
        sys.exit("the CHNOSZ version is not named at the top of obigt_thermo.csv")
    chnosz_version = m.group(1)
    files, out, report = {}, [], []

    def database_file(repository, version, path, kind):
        key = (repository, version, path)
        if key not in files:
            text = fetch(cache, repository, version, path)
            files[key] = read_obigt(text, path.startswith("inst/extdata/Berman/")) if kind == "obigt" else READERS[kind](text)
        return files[key]

    def add(data_file, database, row, state, listed_as, entry, source, matched_by="name and number"):
        repository, version, path = source
        out.append({
            "data_file": data_file, "database": database, "name": row["name"], "formula": row["formula"], "state": state,
            "listed_as": listed_as, "number_listed": entry["text"], "matched_by": matched_by, "published_with": PUBLISHED_WITH[repository],
            "source_file": path.split("/")[-1], "line": entry["line"], "address": address(repository, version, path, entry),
        })

    def other_database(data_file, database, row, written, c):
        """A value that is only listed beside the answer: the entry of that database for this mineral, if it can be told."""
        source = LIBRARY_SOURCES.get(database)
        if not source:
            c["no database file"] += 1
            return
        repository, version, path, kind = source
        version = version or chnosz_version
        table = database_file(repository, version, path, kind)
        plain = re.sub(r"\s+\[[^\]]*\]$", "", row["name"])
        named = [(n, e) for n, es in table.items() if letters(n) == letters(plain) for e in es]
        if kind == "phreeqc":
            if len(set(n for n, e in named)) == 1 and named[-1][1]["value"] is not None:
                add(data_file, database, row, "", named[-1][0], named[-1][1], (repository, version, path), "name")
                c["name"] += 1
            else:
                c["not found"] += 1
            return
        both = [(n, e) for n, e in named if agrees(e["value"] / 1000.0, written)]
        if both:
            add(data_file, database, row, "", both[-1][0], both[-1][1], (repository, version, path))
            c["name and number"] += 1
            return
        mine = atoms_of(row["formula"])
        same = [(n, e) for n, es in table.items() for e in es if agrees(e["value"] / 1000.0, written) and same_atoms(e.get("atoms"), mine)]
        if len(same) == 1:
            add(data_file, database, row, "", same[0][0], same[0][1], (repository, version, path), "formula and number")
            c["formula and number"] += 1
        else:
            c["not found"] += 1

    # --- the reaction database: every row says which of OBIGT's files it came from (column origin) ---
    counts = {"linked": 0, "linked under the database's own name": 0, "not from a database file": 0, "not found": []}
    for row in rows_of(OBIGT_CSV):
        origin = row["origin"]
        if origin == "measured_library.csv":
            counts["not from a database file"] += 1                    # linked below, through its library database (column ref)
            source = LIBRARY_SOURCES.get(row["ref"])
            if source:
                repository, version, path, kind = source
                entries = [e for e in database_file(repository, version, path, kind).get(row["name"], []) if agrees(e["value"] / 1000.0, row["dGf_kJ_mol"])]
                if entries:
                    add("obigt_thermo.csv", row["ref"], row, row["state"], row["name"], entries[-1], (repository, version, path))
            continue
        if not re.match(r"^(OBIGT|Berman)/[^/]+\.csv$", origin):
            counts["not from a database file"] += 1                    # added from a publication, or the water model
            continue
        path = "inst/extdata/" + origin
        table = database_file(CHNOSZ, chnosz_version, path, "obigt")
        berman = origin.startswith("Berman/")
        same = [e for e in table.get(row["name"], []) if (berman or e["state"] == row["state"]) and agrees(e["value"] / 1000.0, row["dGf_kJ_mol"])]
        if same:
            add("obigt_thermo.csv", "OBIGT", row, row["state"], row["name"], same[-1], (CHNOSZ, chnosz_version, path))
            counts["linked"] += 1
            continue
        # a mineral that OBIGT lists under the name of its compound: same file, same formula, same state, same number, and only one such entry
        other = [(n, e) for n, es in table.items() for e in es
                 if not berman and e["state"] == row["state"] and e["formula"] == row["formula"] and agrees(e["value"] / 1000.0, row["dGf_kJ_mol"])]
        if len(other) == 1:
            add("obigt_thermo.csv", "OBIGT", row, row["state"], other[0][0], other[0][1], (CHNOSZ, chnosz_version, path))
            counts["linked under the database's own name"] += 1
        else:
            counts["not found"].append(row["name"])
    report.append(("OBIGT (obigt_thermo.csv)", counts))

    # --- the measured library: every row names its database (column database) ---
    per = {}
    for row in rows_of(LIBRARY_CSV):
        database = row["database"]
        c = per.setdefault(database, {"rows": 0, "linked": 0, "no database file": 0, "not found": []})
        c["rows"] += 1
        source = LIBRARY_SOURCES.get(database)
        if not source:
            c["no database file"] += 1                                 # a single paper or a printed handbook
            continue
        repository, version, path, kind = source
        version = version or chnosz_version
        table = database_file(repository, version, path, kind)
        plain = re.sub(r"\s+\[[^\]]*\]$", "", row["name"])            # "Analcime [NaAlSi2O6(H2O)]" is listed as Analcime
        listed_as = LISTED_UNDER.get((database, row["name"]), plain)
        logk = re.match(r"^from log K (-?\d+(?:\.\d+)?)", row["conversion"])
        if kind == "phreeqc":
            entries = [e for e in table.get(listed_as, []) if logk and e["value"] is not None and agrees(e["value"], logk.group(1))]
        else:
            entries = [e for e in table.get(listed_as, []) if not logk and agrees(e["value"] / 1000.0, row["dGf_kJ_mol"])]
        if entries:
            add("measured_library.csv", database, row, "", listed_as, entries[-1], (repository, version, path))
            c["linked"] += 1
        else:
            c["not found"].append(row["name"])
    for database in sorted(per):
        report.append((database + " (measured_library.csv)", per[database]))

    # --- the values of the other databases, listed beside an answer but not used for it ---
    others = {}
    blank = lambda: {"values": 0, "name and number": 0, "formula and number": 0, "name": 0, "no database file": 0, "not found": 0}
    for row in rows_of(LIBRARY_CSV):
        for database, written in values_listed(row["all_values"]):
            if database != row["database"]:
                c = others.setdefault(database + " beside a library value", blank())
                c["values"] += 1
                other_database("measured_library.csv", database, row, written, c)
    for row in rows_of(CROSS_CSV):
        row = {"name": row["mineral"], "formula": row["formula"], "all_values": row["all_values"]}
        for database, written in values_listed(row["all_values"]):
            if database != "OBIGT":                                    # OBIGT's own entry is linked above
                c = others.setdefault(database + " beside a reaction-database value", blank())
                c["values"] += 1
                other_database("base_crosscheck.csv", database, row, written, c)
    for title in sorted(others):
        others[title]["not found"] = ["%d" % others[title]["not found"]] if others[title]["not found"] else []
        report.append((title, others[title]))

    keys = [(o["data_file"], o["database"], o["name"], o["formula"], o["state"]) for o in out]
    if len(set(keys)) != len(keys):
        sys.exit("two lines for one entry; nothing written")

    with open(OUT_CSV, "w", encoding="utf-8", newline="") as fh:
        fh.write("# Where each measured number of the calculator literally is: the entry in the database's own published file. Made by tools/redox/build_entry_links.py. Not typed by hand.\n")
        fh.write("# number_listed is the number as the database writes it, in its own unit and scale. For the number an answer uses (data_file obigt_thermo.csv or measured_library.csv, in the row's own database)\n")
        fh.write("#   a line is written only if both the name and the number were found in that file. The values of the other databases, which are only listed beside an answer, are looked up as far as\n")
        fh.write("#   can be told, and matched_by says how: name and number; formula and number (the database lists the compound under another name, and exactly one of its entries has that number and the same atoms);\n")
        fh.write("#   or name (a database that lists log K: its entry of that name; a log K cannot be compared with a formation energy at a glance).\n")
        fh.write("# OBIGT and SUPCRT92: github.com/%s at version %s (the version obigt_thermo.csv was converted from).\n" % (CHNOSZ, chnosz_version))
        fh.write("# Thermoddem, LLNL, ThermoChimie: the PHREEQC program's database folder, github.com/%s at version %s.\n" % PHREEQC)
        fh.write("# SUPCRT16, SUPCRTBL, AQ17, HERACLES, MINES16: the database files shipped with Reaktoro, github.com/%s at version %s.\n" % REAKTORO)
        fh.write("# The versions are fixed, so a line number always points at the same entry. The address opens the file on GitHub with the entry's lines marked, from its name to its number;\n")
        fh.write("#   the HERACLES file is too large for GitHub to show, so its address opens the plain file and the browser jumps to the entry. Computed values have their links in computed_energies.csv.\n")
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)

    print("wrote %s: %d entries" % (os.path.relpath(OUT_CSV, SITE), len(out)))
    for title, c in report:
        missing = c.pop("not found")
        shown = ("; NOT FOUND " + missing[0]) if missing and missing[0].isdigit() else \
            ("; NOT FOUND %d: %s" % (len(missing), ", ".join(missing[:12]) + (" ..." if len(missing) > 12 else ""))) if missing else ""
        print("  %-48s %s%s" % (title, ", ".join("%s %d" % (k, v) for k, v in c.items() if v), shown))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--cache" and len(args) == 2:
        main(args[1])
    elif not args:
        main(os.path.join(tempfile.gettempdir(), "redox_database_files"))
    else:
        sys.exit(__doc__)
