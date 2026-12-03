/* minerals.js - which formation energy is used for a mineral.
 *
 * The engine (engine.js) turns one species with a formation energy into a redox value. This file decides which
 * species that is, for every name on the IMA list:
 *   1. a measured value under that name: the entry with the mineral's ideal formula, or else the nearest measured
 *      composition, used exactly as measured and said so   (lookup, sameCompound, oneFor). The values come from the
 *      published databases and, where a library row is marked "paper", from a single published paper
 *      (redox/sources/literature_values.csv, added by tools/redox/add_literature_values.py)
 *   2. a computed energy (density functional theory) on the mineral's own observed structure   (fallback, computed_energies.csv)
 *   3. otherwise no value. Formula estimates are not used: a formation energy has to carry the structure.
 * No value is ever borrowed: not from another mineral with the same formula, not from a nearby composition, and not
 * from another water content.
 * resolve() makes that choice for a list of names and evaluate() runs the engine on the result. Nothing in this
 * file touches the web page: the same code runs on its own under Node (tests/make_table.js).
 */
(function (root) {
  "use strict";
  var MR = root.MineralRedox;
  // Everything read from the data files, and the conditions of the calculation.
  var S = { base: [], user: [], db: [], water: null, elements: [], byName: Object.create(null), byBase: Object.create(null), pH: 7, solutes: 1,
            model: null, lib: [], libByName: Object.create(null), libByBase: Object.create(null), libByComp: Object.create(null),
            cross: Object.create(null), ima: Object.create(null), imaList: [], imaExtra: [],
            computed: Object.create(null), dft: "mp" };            // dft: which computed source the user picked, "mp" or "oqmd"

  // ------------------------------------------------------------- names
  // Published databases the second tier of measured values is read from (see How it is calculated).
  var DB_NAMES = { Thermoddem: "Thermoddem V1.10 (Blanc et al. 2012)", ThermoChimie: "ThermoChimie v10a (Giffaut et al. 2014)",
                   SUPCRTBL: "SUPCRTBL (Zimmer et al. 2016, minerals of Holland & Powell 2011)", MINES16: "MINES database, 2016 version (Gysi 2017)",
                   AQ17: "AQ17 (Miron et al. 2017, minerals of Holland & Powell 1998)", SUPCRT16: "SUPCRT slop16 file (Johnson et al. 1992 and updates)",
                   SUPCRT92: "SUPCRT92 minerals (Helgeson et al. 1978)", LLNL: "LLNL thermo.com.V8.R6.230 (llnl.dat of PHREEQC)",
                   HERACLES: "HERACLES database (Paul Scherrer Institut)",
                   "CRC Handbook": "CRC Handbook of Chemistry and Physics" };
  // Spellings a mineral list may use, mapped to the name the database uses for the same phase.
  var ALIASES = { baryte: "barite", celestine: "celestite", titanite: "sphene", sulphur: "sulfur",
                  lollingite: "loellingite", hubnerite: "huebnerite", bohmite: "boehmite", mercury: "quicksilver",
                  aluminium: "aluminum", hydroxylapatite: "hydroxyapatite", clinoenstatite: "enstatite,clino",
                  protoenstatite: "enstatite,proto", cobaltpentlandite: "Co-pentlandite", "bixbyite(mn)": "bixbyite" };
  var LETTERS = { "\u03b1": "alpha", "\u03b2": "beta", "\u03b3": "gamma", "\u03b4": "delta", "\u00df": "ss", "\u00f8": "o", "\u00d8": "O",
    "\u0142": "l", "\u0141": "L", "\u0111": "d", "\u00e6": "ae", "\u0153": "oe", "\u2032": "", "'": "", "\u2019": "" };
  function plain(t) {            // a name in plain letters: Achavalite for Ach\u00e1valite, Domeykite-beta for Domeykite-\u03b2
    return String(t).replace(/[\u03b1-\u03b4\u00df\u00f8\u00d8\u0142\u0141\u0111\u00e6\u0153\u2032'\u2019]/g, function (ch) { return LETTERS[ch]; })
      .normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  }
  function norm(t) {
    return plain(t).toLowerCase().replace(/[\s_\-()]+/g, "");
  }
  function count(v) { return String(parseFloat(v.toPrecision(3))); }
  function cond() { return new MR.Conditions(S.elements.length ? S.db.concat(S.elements) : S.db, S.water, S.pH, S.solutes); }
  function byG(list) { return list.slice().sort(function (a, b) { return a.G - b.G; }); }
  // ------------------------------------- measured values from the other databases
  function compKey(comp) {
    var els = Object.keys(comp).sort(), n = 0;
    els.forEach(function (e) { n += comp[e]; });
    // ## atom fraction of each element = n(element) / n(all atoms)
    return els.map(function (e) { return e + (comp[e] / n).toFixed(4); }).join("|");
  }
  function atomsOf(comp) { return Object.keys(comp).reduce(function (a, e) { return a + comp[e]; }, 0); }
  function sortLib(list) {   // critically evaluated sources first, then the most stable per atom
    return list.slice().sort(function (a, b) {
      // ## most stable = lowest ΔfG per atom
      return (b.lib.evaluated - a.lib.evaluated) || (a.G / atomsOf(a.comp) - b.G / atomsOf(b.comp));
    });
  }

  // -------------------------------------------- reading the data files
  function table(text) {            // a CSV file with a header line, as a list of { column: value }; lines that start with # are notes
    var lines = String(text || "").split(/\r?\n/).filter(function (l) { return l && l.charAt(0) !== "#"; });
    var head = lines.length ? MR.splitCSVLine(lines[0]) : [];
    return lines.slice(1).map(function (line) { var f = MR.splitCSVLine(line), row = {}; head.forEach(function (h, i) { row[h] = f[i]; }); return row; });
  }
  // "Thermoddem -11046.17; SUPCRTBL -9832.19" as [{ db, G }]: the value each database lists, nothing else.
  function listed(text) {
    var out = [];
    String(text || "").split(";").forEach(function (part) {
      var m = /^\s*(.+?)\s+(-?\d+(?:\.\d+)?)\s*$/.exec(part);
      if (m) out.push({ db: m[1], G: parseFloat(m[2]) });
    });
    return out;
  }
  function loadLibrary(text) {            // measured_library.csv: measured values from the databases other than the base one, and from single papers
    table(text).forEach(function (f) {
      var sp;
      try { sp = MR.makeSpecies(f.name, f.formula, "cr", parseFloat(f.dGf_kJ_mol), f.database, "", ""); }
      catch (e) { return; }
      if (!isFinite(sp.G)) return;
      sp.lib = { db: f.database, n: parseInt(f.databases, 10),
                 evaluated: f.evaluated === "yes", paper: f.evaluated === "paper", conversion: f.conversion || "", note: f.source_note || "", all: f.all_values || "" };
      sp.lib.vals = listed(sp.lib.all);
      sp.lib.flag = sp.lib.paper ? (/; flag: (.+)$/.exec(sp.lib.conversion) || [])[1] || "" : "";            // what the source file flags about a paper's value
      // a database row: the database, how its value was converted, and the database's own reference codes.
      // a paper row (evaluated = paper): source_note is the full reference, conversion says how the paper got the value.
      sp.citation = sp.lib.paper ? sp.lib.note + (sp.lib.conversion ? "; " + sp.lib.conversion : "")
        : (DB_NAMES[sp.lib.db] || sp.lib.db) + (sp.lib.conversion ? "; " + sp.lib.conversion : "") + (sp.lib.note ? "; " + sp.lib.note : "");
      S.lib.push(sp);
      var k = norm(sp.name), b = norm(sp.name.split(/[,(\[]/)[0]), c = compKey(sp.comp);
      (S.libByName[k] = S.libByName[k] || []).push(sp);
      if (b && b !== k) (S.libByBase[b] = S.libByBase[b] || []).push(sp);
      (S.libByComp[c] = S.libByComp[c] || []).push(sp);
    });
  }
  function loadIma(text) {            // ima_minerals.csv: name, approved formula, the formula computed, oxidation states, note
    S.ima = Object.create(null); S.imaList = [];
    String(text || "").split(/\r?\n/).slice(1).forEach(function (line) {
      if (!line) return;
      var c = MR.splitCSVLine(line), e = { name: c[0], ima: c[1], formula: c[2], states: c[3] || "", note: c[4] || "" };
      if (!e.name) return;
      e.older = /older name/.test(e.note);            // a name the current IMA list no longer carries
      if (!e.older || !S.ima[norm(e.name)]) S.ima[norm(e.name)] = e;
      S.imaList.push(e);
    });
  }
  function loadCross(text) {            // base_crosscheck.csv: the values the other databases list for a mineral of the base database
    table(text).forEach(function (f) {
      S.cross[f.mineral] = { n: parseInt(f.databases_listing_it, 10), vals: listed(f.all_values) };
    });
  }
  // computed_energies.csv: formation energies computed by density functional theory, made by tools/redox/build_computed_sources.py.
  // Only minerals whose Materials Project entry is an observed structure with the mineral's own space group are listed. Each source
  // is kept as it is: the Materials Project entry of that structure, and OQMD's lowest-energy entry of the same composition when
  // the table was built (its structure is not checked). Nothing is averaged, corrected or given a plus-or-minus; the user picks
  // the source (S.dft). Each row carries the web address of its own entry at the Materials Project and of its composition at OQMD.
  // Both are 0 K formation energies: no entropy term is added, so they are not Gibbs energies at 25 C.
  function loadComputed(text) {
    S.computed = Object.create(null);
    table(text).forEach(function (f) {
      var comp, mp = parseFloat(f.materials_project_kJ_mol), oq = parseFloat(f.oqmd_kJ_mol);
      try { comp = MR.parseFormula(f.formula).comp; } catch (e) { return; }
      if (!isFinite(mp)) return;
      S.computed[norm(f.mineral)] = { name: f.mineral, formula: f.formula, key: compKey(comp), atoms: parseFloat(f.atoms),
        // num: the id as the Materials Project's pages show it (a number); page: the web address of the entry itself
        mp: { G: mp, E: parseFloat(f.materials_project_eV_per_atom), id: f.materials_project_id, group: f.materials_project_space_group,
          num: f.materials_project_id_numeric || f.materials_project_id, page: f.materials_project_page || "" },
        oqmd: isFinite(oq) ? { G: oq, E: parseFloat(f.oqmd_eV_per_atom), page: f.oqmd_page || "", data: f.oqmd_data || "" } : null };
    });
  }
  function crossOf(sp) { return sp.ref !== "user" && !sp.lib && sp.state === "cr" ? S.cross[sp.name] : null; }
  // The values the databases list for this species, lowest and highest. Null when fewer than two different values exist:
  // then there is no spread to show, and none is made up.
  function spanOf(sp) {
    var vals = sp && sp.lib ? sp.lib.vals : sp ? (crossOf(sp) || {}).vals : null;
    if (!vals || !vals.length) return null;
    var lo = Infinity, hi = -Infinity;
    vals.forEach(function (v) { if (v.G < lo) lo = v.G; if (v.G > hi) hi = v.G; });
    return hi - lo > 1e-6 ? { lo: lo, hi: hi, n: vals.length, list: vals } : null;
  }
  // The database in use: the base database, with any values added by hand on this page in place of the entries they replace.
  // Measured solids from the other databases that a reaction may also make. The base database holds many oxidation states only
  // as dissolved species, or not at all. A mineral that should turn into bismuth oxide or chromium oxide then had nothing solid to
  // turn into, and its value came out wrong: O2 could not oxidize any antimony or lead(II) mineral, H2 appeared unable to reduce
  // some vanadates, molybdates and tungstates, and a zirconium mineral holding iron(II) looked inert.
  // The rule: for every oxidation state the minerals use, the reaction database gets the most stable measured simple solid (the
  // element with oxygen and hydrogen only) wherever it had none. Where it already has such a solid nothing is added: the
  // other databases then differ from it by less than their own error.
  var EXTRA_PRODUCTS = [
    "Karelianite", "V2O4", "Shcherbinaite",      // vanadium(III), (IV), (V): V2O3, V2O4, V2O5
    "MoO2(s)", "WO2",                            // molybdenum(IV), tungsten(IV)
    "Senarmontite", "Sb2O4", "Sb2O5(s)",         // antimony(III), (IV), (V)
    "Ti2O3", "NbO2",                             // titanium(III), niobium(IV)
    "Plattnerite", "Minium",                     // lead(IV): PbO2, Pb3O4
    "Bi2O3", "HgO(cr)", "Tl2O3", "Ag2O",         // bismuth(III), mercury(II), thallium(III), silver(I)
    "Eskolaite", "CrO2(s)",                      // chromium(III), (IV): Cr2O3, CrO2
    "ZrO2(cr)", "Thorianite"                     // zirconium(IV), thorium(IV): ZrO2, ThO2
  ];
  // Left out on purpose. Ni3O4: it would make NiO oxidize in air, which it does not. Zr(OH)4(am, aged) and Sb(OH)3: listed as more
  // stable than the crystalline oxide plus water, which cannot be. Hg2(OH)2: not a known solid. Solid boric acid, manganite and
  // Ni(OH)2: within 1 to 5 kJ/mol of what the database already holds, and the sources disagree on which side they fall.
  function index() {
    var over = Object.create(null);
    S.user.forEach(function (u) { over[norm(u.sp.name)] = true; });
    S.db = S.base.filter(function (s) { return !(s.state === "cr" && over[norm(s.name)]); })
      .concat(S.lib.filter(function (s) { return EXTRA_PRODUCTS.indexOf(s.name) >= 0; }))
      .concat(S.user.map(function (u) { return u.sp; }));
    S.byName = Object.create(null); S.byBase = Object.create(null);
    S.db.forEach(function (s) {
      if (s.state !== "cr") return;
      var k = norm(s.name), b = norm(s.name.split(",")[0]);
      (S.byName[k] = S.byName[k] || []).push(s);
      (S.byBase[b] = S.byBase[b] || []).push(s);
    });
    S.imaExtra = S.imaList.filter(function (e) { var k = norm(e.name); return !S.byName[k] && !S.libByName[k]; });
  }

  // -------------------------------- finding a mineral in the databases
  function imaFind(text) {            // an IMA entry by name; also Oldsite for Oldsite-(K), and a name with its polytype suffix
    var k = norm(text), e = S.ima[k];
    if (e || !k) return e;
    var stem = norm(String(text).replace(/-[A-Z]?\d[A-Za-z0-9]*$/, ""));
    if (stem !== k && S.ima[stem]) return S.ima[stem];
    var hits = S.imaList.filter(function (x) { return x.name.indexOf("-(") > 0 && norm(x.name.slice(0, x.name.indexOf("-("))) === k; });
    return hits.length === 1 ? hits[0] : undefined;
  }
  // Find a mineral by name, formula, alternative spelling, or the part of a name before a comma.
  function lookup(text) {
    text = String(text || "").trim();
    var out = { hits: [], by: "", readable: false, error: "" };
    if (!text) return out;
    try {
      var hits = MR.find(S.db, text).filter(function (h) { return !/_liq$/.test(h.name); });      // liquid sulfur is not a mineral
      out.readable = true;
      if (hits.length) {
        var bare = text.replace(/\((aq|g|gas|cr|s|liq|l)\)$/i, "").trim().toLowerCase();
        out.hits = hits;
        out.by = hits.some(function (h) { return h.name.toLowerCase() === bare; }) ? "name" : "formula";
        if (out.by === "formula" && hits[0].state === "cr") {      // minerals of the same formula in the other databases
          var more = S.libByComp[compKey(hits[0].comp)];
          if (more) out.hits = hits.concat(sortLib(more));
        }
        return out;
      }
    } catch (err) { out.error = err.message; }
    var key = norm(text), alias = Object.prototype.hasOwnProperty.call(ALIASES, key) ? norm(ALIASES[key]) : null;
    if (alias && S.byName[alias]) { out.hits = byG(S.byName[alias]); out.by = "synonym"; }
    else if (S.byName[key]) { out.hits = byG(S.byName[key]); out.by = "name"; }
    else if (S.byBase[key]) { out.hits = byG(S.byBase[key]); out.by = "name"; }
    if (!out.hits.length && S.lib.length) {                        // not in the base database: the other databases
      var named = S.libByName[key] || (alias && S.libByName[alias]);
      if (named) { out.hits = sortLib(named); out.by = "name"; }
      else if (out.readable) {
        try { var same = S.libByComp[compKey(MR.parseFormula(text).comp)]; if (same) { out.hits = sortLib(same); out.by = "formula"; } }
        catch (e) { /* not a formula after all */ }
      }
      if (!out.hits.length && S.libByBase[key]) { out.hits = sortLib(S.libByBase[key]); out.by = "name"; }
    }
    return out;
  }
  // A database entry is used for an IMA mineral of the same name only if it is that compound. Petrological databases reuse
  // mineral names for other phases (their "hollandite" is KAlSi3O8), and some list a simpler or drier formula.
  var REE = { La: 1, Ce: 1, Pr: 1, Nd: 1, Sm: 1, Eu: 1, Gd: 1, Tb: 1, Dy: 1, Ho: 1, Er: 1, Tm: 1, Yb: 1, Lu: 1, Y: 1 };
  function heavyOf(comp) {
    var o = {}, tot = 0;
    Object.keys(comp).forEach(function (e) { if (e === "O" || e === "H") return; var k = REE[e] ? "REE" : e; o[k] = (o[k] || 0) + comp[e]; tot += comp[e]; });
    Object.keys(o).forEach(function (k) { o[k] /= tot || 1; });
    return o;
  }
  function imaComp(e) {
    if (e._comp === undefined) {
      try { e._comp = MR.parseFormula(e.formula).comp; } catch (err) { e._comp = null; }
      var all = function (text) { var o = {}; (text.match(/[A-Z][a-z]?/g) || []).forEach(function (x) { o[REE[x] ? "REE" : x] = 1; }); return o; };
      e._allowed = all(e.ima);
      if (/REE|Ln/.test(e.ima)) e._allowed.REE = 1;
      var core = e.ima, before;                      // what is left when every mixed site "(A,B)" is taken out: the elements the mineral must have
      do { before = core; core = core.replace(/\([^()\[\]{}]*,[^()\[\]{}]*\)|\[[^()\[\]{}]*,[^()\[\]{}]*\]|\{[^()\[\]{}]*,[^()\[\]{}]*\}/g, " "); } while (core !== before);
      core = core.replace(/\(\?\)|\[[^\]]*[<>≈=][^\]]*\]|\([^)]*[<>≈=][^)]*\)/g, " ")
        .replace(/[A-Z][a-z]?(?:\d[+\-])?(?=(?:\d*\.?\d*[\-+])?\d*\.?\d*[xyzn](?![a-z]))/g, " ")              // an amount that depends on x can be zero
        .replace(/[A-Z][a-z]?(?:\d[+\-])?(?=0(?:\.0+)?-\d|\d*\.?\d+-0(?:\.0+)?(?!\d))/g, " ");                 // so can a range that reaches zero
      e._must = all(core);
    }
    return e._comp;
  }
  function sameCompound(sp, e) {
    var B0 = imaComp(e);
    if (!B0) return true;
    var A = heavyOf(sp.comp), B = heavyOf(B0), fixed = function (k) { return k === "REE" || k in MR.FIXED; };
    if (!Object.keys(A).length || !Object.keys(B).length) return Object.keys(A).length === Object.keys(B).length;
    if (!!sp.comp.O !== !!B0.O) return false;                         // an oxide is not a chloride
    var strayFixed = 0, strayFree = 0, lostFree = 0, lostMust = 0, k;
    for (k in A) if (!e._allowed[k]) { if (fixed(k)) strayFixed += A[k]; else strayFree += A[k]; }
    for (k in B) if (!(k in A)) {
      if (!fixed(k)) lostFree += B[k];                                   // an element that can change oxidation state is missing
      else if (e._must[k]) lostMust += B[k];                             // an element the mineral must have is missing
    }
    return strayFree < 0.01 && strayFixed < 0.05 && lostFree < 0.03 && lostMust < 0.12;
  }
  // Hits for a name that is also an IMA mineral: only those that are that mineral.
  function imaHits(text, r) {
    var e = imaFind(text);
    if (!e || !e.formula || !r.hits.length || r.by === "formula") return null;
    var keep = r.hits.filter(function (h) { return sameCompound(h, e); });
    if (keep.length === r.hits.length) return null;
    var dropped = r.hits.filter(function (h) { return keep.indexOf(h) < 0; });
    r.hits = keep;
    return dropped;
  }

  // --------------------------------------------- one entry per mineral
  // One value per mineral. A database can list a mineral several times: other compositions of a solid solution, a natural and a
  // synthetic sample, two forms of the same formula. The entry with the ideal composition is used as it stands (the first of them
  // in database order: base database, then evaluated sources, then the most stable). If no entry has the ideal composition, the
  // nearest measured entry is used exactly as measured, for its own formula, and the row says so. No value is ever shifted.
  var SAME = 0.002;            // summed atom-fraction difference below which two formulas count as the same
  function apart(a, b) {            // summed difference of atom fractions: 0 for the same formula, 2 for nothing in common
    var na = atomsOf(a), nb = atomsOf(b), d = 0, k;
    // ## distance = Σ over elements of | fraction in a − fraction in b |
    for (k in a) d += Math.abs(a[k] / na - (b[k] || 0) / nb);
    for (k in b) if (!(k in a)) d += b[k] / nb;
    return d;
  }
  function oneFor(e, hits) {
    var ideal = imaComp(e);
    if (!ideal || !hits.length) return { sp: hits[0], basis: "" };
    var best = null, bd = Infinity;
    hits.forEach(function (h) { var d = apart(h.comp, ideal); if (d < SAME && bd >= SAME || d < bd - 1e-9 && d >= SAME) { bd = d; best = h; } });
    if (bd < SAME) return { sp: best, basis: "" };
    // A measurement of this mineral always wins, used exactly as measured. If the databases measured it at another
    // composition or water content, that measured compound is the one computed, under its own formula; it is never shifted
    // to the ideal formula.
    return { sp: best, basis: "", asMeasured: true, flags: ["measured as " + best.formula + ", not the ideal formula " + e.formula + "; the value is for the measured composition"] };
  }

  // --------------------------- when nothing is measured under the name
  function oxalates(formula) {            // oxalate groups per formula unit: what the formula has with the C2O4 groups, minus what it has without them
    try {
      var all = MR.makeSpecies("x", formula, "cr", 0).comp.C || 0, rest = formula.replace(/\(C2O4\)/g, "(O4)").replace(/C2O4/g, "O4");
      return (all - (MR.makeSpecies("x", rest, "cr", 0).comp.C || 0)) / 2;
    } catch (e) { return 0; }
  }
  function attachStates(sp, hints) {            // oxidation states read from the IMA formula
    var h = hints && root.MineralEstimator ? root.MineralEstimator.parseHints(hints) : null;
    if (h && !h.organic && !h.reduced && !h.unbalanced && !h.nostate && Object.keys(h.states).length) { sp.states = h.states; sp.nh4 = h.nh4; }
    else if (h && h.organic && !h.reduced && !h.unbalanced && !h.nostate) {       // an oxalate: its carbon is +3
      var ox = (sp.formula.match(/C2O4/g) || []).length ? oxalates(sp.formula) : 0;
      if (ox > 0 && Math.abs((sp.comp.C || 0) - 2 * ox - (h.states["C4+"] || 0)) < 1e-6) {
        sp.states = Object.assign({}, h.states); sp.states["C3+"] = 2 * ox; sp.nh4 = h.nh4;
      }
    }
    return sp;
  }
  // What a mineral would do, worked out from its formula alone: with a formation energy far too
  // high to be its own end state, the products and the electron count depend only on composition.
  function shapeOf(label, formula) {
    try {
      var sp = MR.makeSpecies(label, formula, "cr", 1e7, "none", "", "");
      var c = cond(), ox = c.equilibrate(sp, c.E_O2), red = c.equilibrate(sp, c.E_H2);
      return { fuel: ox.n > 0 ? ox.n : 0, oxidant: red.n < 0 ? -red.n : 0, inert: ox.n === 0 && red.n === 0 };
    } catch (err) { return null; }
  }
  // Where no measured value exists (fallback below): the same mineral under another spelling, a computed energy listed for this
  // mineral, the native element, or nothing. The species made here is used only in its own calculation; it never enters the
  // database, so it cannot become a product elsewhere.
  // Hand recipes on a mineral's row ("parts=...;pm=..." or "dG=...") are no longer used for any value: recipeOf only strips them
  // so the oxidation states on the same row can still be read.
  function recipeOf(hints) {
    var m = /(?:^|;)parts=([^;]+)/.exec(hints || ""), u = /(?:^|;)pm=([\d.]+)/.exec(hints || "");
    var d = /(?:^|;)dG=(-?[\d.]+)/.exec(hints || "");      // dG=: a formation energy worked out by hand from a measured heat of formation
    if (!m && !d) return null;
    return { parts: m ? m[1].split("|").map(function (t) { var q = t.split("*"); return [q[0], q.length > 1 ? parseFloat(q[1]) : 1]; }) : [],
             dG: d ? parseFloat(d[1]) : null,
             pm: u ? parseFloat(u[1]) : 100, hints: hints.replace(/(?:^|;)(?:parts|pm|dG)=[^;]*/g, "").replace(/^;/, "") };
  }
  function partOf(text) {
    if (/^([A-Z][a-z]?|N2|H2|O2)$/.test(text)) return { G: 0, comp: MR.parseFormula(text).comp, name: text };
    var hits = [], ion = /[+-]\d*$/.test(text);
    try { hits = MR.find(S.db, text); } catch (e) { hits = []; }
    if (ion) hits = hits.filter(function (t) { return t.state === "aq" && t.formula === text; });
    else if (text === "H2O") hits = S.db.filter(function (t) { return t.formula === "H2O" && t.state !== "gas" && t.state !== "aq" && t.state !== "cr"; });
    else if (!/\)$/.test(text) || /\)\d*$/.test(text) && !/\((aq|g|gas|cr|s|liq|l)\)$/i.test(text)) {
      hits = hits.filter(function (t) { return t.state === "cr"; }).sort(function (a, b) { return a.G - b.G; });
      if (!hits.length) { try { var lib = S.libByComp[compKey(MR.parseFormula(text).comp)]; if (lib) hits = sortLib(lib); } catch (e) { hits = []; } }
    }
    return hits.length ? { G: hits[0].G, comp: hits[0].comp, name: text } : null;
  }
  var ELEMENT_NAMES = { Ag: ["silver"], Al: ["aluminum", "aluminium"], As: ["arsenic"], Au: ["gold"], B: ["boron"], Bi: ["bismuth"], C: ["graphite"],
    Cd: ["cadmium"], Ce: ["cerium"], Co: ["cobalt"], Cr: ["chromium"], Cu: ["copper"], Fe: ["iron"], Ga: ["gallium"], Hg: ["mercury"], In: ["indium"],
    Ir: ["iridium"], Mo: ["molybdenum"], Nb: ["niobium"], Ni: ["nickel"], Os: ["osmium"], Pb: ["lead"], Pd: ["palladium"], Pt: ["platinum"],
    Rh: ["rhodium"], Ru: ["ruthenium"], S: ["sulfur", "sulphur"], Sb: ["antimony"], Se: ["selenium"], Si: ["silicon"], Sn: ["tin"], Ta: ["tantalum"],
    Te: ["tellurium"], Ti: ["titanium"], Tl: ["thallium"], V: ["vanadium"], W: ["tungsten"], Zn: ["zinc"], Zr: ["zirconium"] };
  function spell(t) { return String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z]/g, ""); }
  function lev(a, b) {
    var d = [], i, j, p, t;
    for (j = 0; j <= b.length; j++) d[j] = j;
    for (i = 1; i <= a.length; i++) { p = d[0]; d[0] = i; for (j = 1; j <= b.length; j++) { t = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, p + (a[i - 1] === b[j - 1] ? 0 : 1)); p = t; } }
    return d[b.length];
  }
  function fallback(name, formula, hints) {
    var out = { sp: null, basis: "", span: null, flags: [], reason: "", twin: "", shape: null, formula: formula };
    var parsed, label = name || formula;
    try { parsed = MR.parseFormula(formula); } catch (err) { out.reason = "the formula " + formula + " could not be read"; return out; }
    var rec = recipeOf(hints);
    if (rec) hints = rec.hints;
    // No stand-ins: another mineral's measured value is never used, even when it has the same formula (a polymorph is a
    // different phase with a different energy).
    // The one exception is the same mineral spelled differently in a database (Bloedite for Blödite): same formula, a name one
    // or two letters away, and not itself the name of another current IMA mineral (orpiment is not anorpiment).
    if (name) {
      var same = [];
      try { same = MR.find(S.db, formula).filter(function (t) { return t.state === "cr"; }); } catch (e) { same = []; }
      if (!same.length && S.libByComp[compKey(parsed.comp)]) same = sortLib(S.libByComp[compKey(parsed.comp)]);
      same = same.filter(function (t) {
        var a = spell(name), b = spell(t.name), other = S.ima[norm(t.name)];
        return a !== b && !/^[A-Z][a-z]?[0-9]/.test(t.name) && (other ? other.older : true) && (lev(a, b) <= 2 || a.indexOf(b) >= 0 || b.indexOf(a) >= 0) && Math.abs(b.length - a.length) <= 4;
      });
      if (same.length) {
        out.sp = attachStates(MR.makeSpecies(label, formula, "cr", same[0].G, same[0].ref, "measured value, listed in the database as " + same[0].name, ""), hints);
        out.basis = "spelling"; out.twin = same[0].name;
        out.sp.readFrom = same[0];            // the database entry the number was read from (the page links to its row)
        out.span = spanOf(same[0]);
        out.flags = [];            // the answer already says which database spelling it was found under
        return out;
      }
    }
    // Only two sources are allowed: a measurement of this mineral, or a DFT energy computed on this mineral's own
    // structure (an observed structure whose space group agrees with the IMA one). No formula estimates, no recipes, no
    // sums of other compounds: a formation energy has to carry the structure.
    // A computed energy is looked up by the mineral's name only, never by a formula someone typed: the entry belongs to this
    // mineral's structure. The user picks the source; the other one is reported beside it, never mixed in.
    var cKey = compKey(parsed.comp), cp = name ? S.computed[norm(name)] : null;
    if (cp && cp.key === cKey) {
      var use = S.dft === "oqmd" && cp.oqmd ? "oqmd" : "mp", src = cp[use];
      out.sp = attachStates(MR.makeSpecies(label, formula, "cr", src.G, "dft", use === "mp"
        ? "Materials Project entry " + cp.mp.num + " (space group " + cp.mp.group + ", this mineral's observed structure), 0 K formation energy, no entropy term; not measured"
        : "OQMD, lowest-energy entry of this composition when the table was built (structure not checked), 0 K formation energy, no entropy term; not measured", ""), hints);
      out.basis = "dft"; out.dft = cp; out.dftSource = use; out.span = null;
      out.flags = ["computed (DFT) 0 K formation energy with no entropy term, so not a Gibbs energy at 25 \u00b0C"];
      if (S.dft === "oqmd" && !cp.oqmd) out.flags.push("OQMD has no entry for this composition, so the Materials Project value is used");
      var other = use === "mp" ? cp.oqmd : cp.mp;
      if (other) out.flags.push((use === "mp" ? "OQMD" : "the Materials Project") + " gives " + other.G.toFixed(1).replace("-", "\u2212") + " kJ/mol instead");
      return out;
    }
    // A native element in its reference state is zero by definition. Only the mineral named after the element counts (Antimony,
    // Iridium, Silicon): a polymorph or alloy reduced to one element (diamond, lonsdaleite, deltanitrogen, rutheniridosmine,
    // paradocrasite, taenite) is not the reference state, so it gets no value.
    var els = Object.keys(parsed.comp);
    if (els.length === 1) {
      if (name && ELEMENT_NAMES[els[0]] && ELEMENT_NAMES[els[0]].indexOf(norm(name)) >= 0) {
        out.sp = MR.makeSpecies(label, formula, "cr", 0, "element", "element in its reference state, formation energy zero by definition", "");
        out.basis = "element";
        return out;
      }
      out.reason = "a form of " + els[0] + " other than the native element itself";
      out.shape = shapeOf(label, formula);
      return out;
    }
    out.reason = cp && cp.key === cKey ? "no measured formation energy, and the computed one (" + (cp.match || "no structure listed") + ") is not on its own structure"
      : "no database lists it, and no computed entry has its observed structure";
    out.shape = shapeOf(label, formula);
    return out;
  }

  // ------------------------------- a list of names to a list of values
  // Every name or formula on a list becomes one row: which species is computed, and on what basis. This is the whole
  // decision behind a published value; evaluate() below then runs the engine on each row.
  function resolve(entries) {
    var rows = [];
    entries.forEach(function (e) {
      if (e.problem) { rows.push({ input: e.input, status: "not computed", reason: e.problem }); return; }
      if (e.sp) { rows.push({ input: e.input, sp: e.sp, by: "added by hand", basis: "measured" }); return; }
      var key = e.name || e.formula, r = lookup(key), other = imaHits(key, r);
      var e1 = r.hits.length && r.by !== "formula" && !(e.name && e.formula && e.formula !== e.name) ? imaFind(key) : null;
      if (e1 && e1.formula) {                    // an IMA mineral: one row, for its ideal formula
        var one = oneFor(e1, r.hits), sp1 = one.sp, f1 = one.flags || [];
        if (!sp1) { rows.push({ input: e.input, status: "no data", reason: one.reason }); return; }
        if (e1.note && r.hits.indexOf(sp1) < 0) f1 = f1.concat(["IMA formula " + e1.ima + ": " + e1.note]);
        if (sp1.lib && sp1.lib.paper) f1 = f1.concat(["value from a single paper (" + sp1.lib.db + ")" + (sp1.lib.flag ? ", flagged: " + sp1.lib.flag : "")]);
        rows.push(one.basis ? { input: e.input, sp: sp1, by: one.basis === "spelling" ? "measured (database spelling)" : one.basis === "proxy" ? "same formula" : one.basis === "dft" ? "computed" : "formula estimate", basis: one.basis, span: one.span, flags: f1, twin: one.twin, dft: one.fb && one.fb.dft, dftSource: one.fb && one.fb.dftSource }
          : sp1.lib ? { input: e.input, sp: sp1, by: r.by, basis: "library", span: spanOf(sp1), flags: f1, show: one.asMeasured ? sp1.formula : e1.formula }
          : { input: e.input, sp: sp1, by: r.by, basis: "measured", span: spanOf(sp1), flags: f1, show: one.asMeasured ? sp1.formula : e1.formula });
        return;
      }
      if (r.hits.length) {
        r.hits.forEach(function (sp) {
          rows.push({ input: e.input, sp: sp, by: r.by, basis: sp.lib ? "library" : "measured", span: spanOf(sp) });
        });
        return;
      }
      var named = e.name && e.formula && e.formula !== e.name;
      var ima = named ? null : imaFind(key);
      if (ima && !ima.formula) { rows.push({ input: e.input || ima.name, status: "no data", reason: (ima.note || "IMA formula could not be read") + ": " + ima.ima }); return; }
      var formula = named ? e.formula : ima ? ima.formula : (r.readable ? key : "");
      if (!formula) { rows.push({ input: e.input, status: "no data", reason: "name not in the database and no formula given" }); return; }
      var fb = fallback(named ? e.name : ima ? ima.name : "", formula, ima ? ima.states : null);
      if (ima && ima.note && fb.sp) fb.flags = (fb.flags || []).concat(["IMA formula " + ima.ima + ": " + ima.note]);
      if (other && other.length && fb.sp) fb.flags = (fb.flags || []).concat(["the databases list " + other[0].name + " as " + other[0].formula + ", which is not the IMA mineral, so that value was not used"]);
      if (fb.sp) {
        rows.push({ input: e.input, sp: fb.sp, by: fb.basis === "spelling" ? "measured (database spelling)" : fb.basis === "proxy" ? "same formula" : fb.basis === "dft" ? "computed" : "formula estimate", basis: fb.basis, span: fb.span, flags: fb.flags, twin: fb.twin, dft: fb.dft, dftSource: fb.dftSource });
      } else if (fb.shape && fb.shape.inert) {
        rows.push({ input: e.input, status: "computed", inertOnly: true, basis: "inert", formula: formula });
      } else {
        rows.push({ input: e.input, status: "no data", reason: fb.reason + (fb.shape ? "; from its formula it is " +
          (fb.shape.fuel ? "a fuel giving up " + count(fb.shape.fuel) : "an oxidant taking " + count(fb.shape.oxidant)) + " electrons" : "") });
      }
    });
    return rows;
  }
  // Runs the engine on every row: the redox value, and its plus-or-minus where the formation energy has an uncertainty.
  function evaluate(rows, c, cache) {            // cache: pass the same Map when a list is evaluated in several pieces
    cache = cache || new Map();
    rows.forEach(function (r) {
      if (!r.sp || r.inertOnly) return;
      var hit = cache.get(r.sp);
      if (!hit) {
        try { hit = { res: MR.analyze(r.sp, c) }; } catch (err) { hit = { error: err.message }; }
        cache.set(r.sp, hit);
      }
      var blind = hit.res && hit.res.role === "inert" && !hit.res.deep ? hit.res.notes.filter(function (n) { return /^no data for /.test(n); })[0] : null;
      if (hit.error) { r.status = "not computed"; r.reason = hit.error; }
      else if (blind) { r.status = "no data"; r.reason = blind.replace(/, so .*$/, ""); r.formula = r.sp.formula; }
      else {
        r.status = "computed"; r.res = hit.res;
        if (r.span) { if (hit.range === undefined || hit.span !== r.span) { hit.range = rangeOf(r.sp, r.span, hit.res, c); hit.span = r.span; } r.range = hit.range; }
      }
    });
    return rows;
  }
  // How much of the formation-energy uncertainty reaches the value. A mineral that changes in water takes its value
  // from what it turns into, so its own energy only matters once the uncertainty is larger than that change.
  function placeholder(flags) {            // formation energy set to zero for want of any model: energies built on it mean nothing
    return (flags || []).some(function (f) { return /formation energy zero/.test(f); });
  }
  function shifted(sp, d) {            // the same mineral with its formation energy moved by d
    var s2 = MR.makeSpecies(sp.name, sp.formula, sp.state, sp.G + d);
    if (sp.states) { s2.states = sp.states; s2.nh4 = sp.nh4; }
    return s2;
  }
  function scoreOf(res) { return res.fuel || res.oxidant || res.deep ? res.number : 0; }
  // The plus-or-minus comes from the databases and nothing else. The whole calculation is run again with the lowest and with
  // the highest formation energy the databases list for this mineral; the ± is how far the value moves. Where fewer than two
  // different values are listed there is no ±: none is assumed. The species the mineral turns into (ions, gases, water) carry
  // no stated error in the databases, so they add nothing.
  function rangeOf(sp, span, res, c) {
    if (!span) return null;
    var v = scoreOf(res), rl, rh, lo, hi;
    try { rl = MR.analyze(shifted(sp, span.lo - sp.G), c); rh = MR.analyze(shifted(sp, span.hi - sp.G), c); } catch (e) { return null; }
    lo = scoreOf(rl); hi = scoreOf(rh);
    var pos = lo > 1e-9 || v > 1e-9 || hi > 1e-9, neg = lo < -1e-9 || v < -1e-9 || hi < -1e-9;
    // flip: the two runs land on opposite sides of zero, or one of them on 0 (inert): a different reaction, or none. The distance between them is then not an
    // uncertainty to print as a plus-or-minus; other is the value on the far side, shown as the alternative.
    // ## ± = larger of | value(lowest listed ΔfG) − value | and | value(highest listed ΔfG) − value |
    return { pm: Math.max(Math.abs(lo - v), Math.abs(hi - v)), lo: lo, hi: hi, resLo: rl, resHi: rh,
             flip: (pos && neg) || (Math.abs(v) > 1e-9 && (Math.abs(lo) < 1e-9 || Math.abs(hi) < 1e-9)), other: Math.abs(lo - v) > Math.abs(hi - v) ? lo : hi };
  }
  // The ± of the value against O2: null where the databases give no spread, or where their spread changes the reaction (flip).
  function errOf(span, res, range) {
    return range && !range.flip ? range.pm : null;
  }
  // The value against H2, where H2 reduces the mineral, with its ± from the same two runs (null where there is none).
  function withH2(res, span, range) {
    if (!res || !res.oxidant) return null;
    var v = res.oxidant.vsH2, pm = null;
    if (range && !range.flip && range.resLo && range.resHi && range.resLo.oxidant && range.resHi.oxidant)
      // ## ± = larger of | value vs H2 (lowest listed ΔfG) − value vs H2 | and the same for the highest
      pm = Math.max(Math.abs(range.resLo.oxidant.vsH2 - v), Math.abs(range.resHi.oxidant.vsH2 - v));
    return { v: v, pm: pm };
  }
  var api = { EXTRA_PRODUCTS: EXTRA_PRODUCTS, errOf: errOf, spanOf: spanOf, listed: listed, table: table, withH2: withH2, S: S, DB_NAMES: DB_NAMES, plain: plain, norm: norm, count: count, cond: cond, byG: byG, compKey: compKey, atomsOf: atomsOf, sortLib: sortLib, loadLibrary: loadLibrary, loadIma: loadIma, loadCross: loadCross, loadComputed: loadComputed, crossOf: crossOf, index: index, imaFind: imaFind, lookup: lookup, imaComp: imaComp, sameCompound: sameCompound, imaHits: imaHits, apart: apart, oneFor: oneFor, attachStates: attachStates, recipeOf: recipeOf, fallback: fallback, resolve: resolve, evaluate: evaluate, placeholder: placeholder, shifted: shifted, scoreOf: scoreOf, rangeOf: rangeOf };
  root.MineralData = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
