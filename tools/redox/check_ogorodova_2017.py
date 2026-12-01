"""Check the two actinolite rows of Table 5 in Ogorodova et al. (2017) against the paper's own Tables 2 and 3.

Why: Table 5 prints the iron subscript of both actinolite rows as 0.8, which cannot be right (the five sites would
not be full). This script shows which iron content reproduces the paper's own numbers, so that the formulas typed
into redox/sources/literature_values.csv can be checked by anyone with the paper in hand.

Every number below is typed from the paper (Geochemistry International 55, 814-821): Table 2 (heat of dissolution
of the natural samples), Table 3 (the reference oxides), Table 4 (natural samples), Table 5 (ideal formulas).
The last block compares the paper's Gibbs energies with tremolite and ferro-actinolite as OBIGT lists them.
Nothing is fitted and nothing is written.

Run:  python3 -I tools/redox/check_ogorodova_2017.py
"""
T = 298.15
MASS = {"Ca": 40.078, "Mg": 24.305, "Fe": 55.845, "Si": 28.0855, "Al": 26.98154, "Na": 22.98977, "O": 15.9994, "H": 1.00794}
# Table 3: heat of dropping into the melt at 973 K, and heat of formation at 25 C (kJ/mol), for the reference compounds
DROP = {"CaO": -21.78, "Mg(OH)2": 111.5, "MgO": 36.38, "Fe2O3": 171.6, "Al2O3": 107.38, "SiO2": 39.43, "Na2O": -111.8}
FORM = {"CaO": -635.1, "Mg(OH)2": -924.5, "MgO": -601.6, "Fe2O3": -826.2, "Al2O3": -1675.7, "SiO2": -910.7, "Na2O": -414.8}
# Table 2: the same heat for the three natural actinolites (kJ/mol) and their molar masses (g/mol)
SAMPLE = {"I": (813.7, 826.41), "II": (620.9, 878.39), "III": (658.0, 871.12)}
# entropies of the elements the paper used (Robie & Hemingway 1995), J/(K mol) per mole of atoms
ELEMENT_S = {"Ca": 42.90, "Mg": 32.67, "Fe": 27.09, "Si": 18.81, "O": 205.15 / 2, "H": 130.68 / 2}
TREMOLITE_S = 548.9                                  # J/(K mol), Robie & Hemingway 1995, the paper's starting point
OBIGT = {"tremolite": -11578.548, "ferro-actinolite": -9839.000}      # kJ/mol, redox/obigt_thermo.csv


def mass(atoms):
    return sum(MASS[e] * n for e, n in atoms.items())


def formation(parts, heat):
    """The paper's equations 9 and 10: heat of formation from the oxides' heats and the mineral's own."""
    # ## dHf(mineral) = sum(drop heats of the oxides) - drop heat of the mineral + sum(dHf of the oxides)
    return sum(n * DROP[k] for k, n in parts.items()) - heat + sum(n * FORM[k] for k, n in parts.items())


def ideal(iron, joule_per_gram, molar_mass):
    """Table 5, 'calculated with regard for m': a natural sample's heat per gram, applied to Ca2Mg(5-x)Fe(x)Si8O22(OH)2."""
    parts = {"CaO": 2, "Mg(OH)2": 1, "MgO": 4 - iron, "Fe2O3": iron / 2, "SiO2": 8}
    return formation(parts, joule_per_gram * molar_mass / 1000)


def amphibole(iron):
    return {"Ca": 2, "Mg": 5 - iron, "Fe": iron, "Si": 8, "O": 24, "H": 2}


print("1. Molar masses (g/mol)")
print("   Ca2Mg4.5Fe0.5Si8O22(OH)2  %.2f   Table 5 prints 828.14" % mass(amphibole(0.5)))
print("   Ca2Mg3Fe2Si8O22(OH)2      %.2f   Table 5 prints 883.49, which is %.2f too high for this formula" % (mass(amphibole(2)), 883.49 - mass(amphibole(2))))

print("\n2. Table 4, the natural samples: heat of formation recomputed from Tables 2 and 3 (kJ/mol)")
print("   sample I    %.1f   printed -12042" % formation({"CaO": 1.95, "Mg(OH)2": 1, "MgO": 3.4, "Fe2O3": 0.25, "Al2O3": 0.05, "SiO2": 8}, SAMPLE["I"][0]))
print("   sample II   %.1f   printed -11462" % formation({"CaO": 2, "Mg(OH)2": 1, "MgO": 1.9, "Fe2O3": 1.05, "Al2O3": 0.1, "SiO2": 7.8}, SAMPLE["II"][0]))
print("   sample III  %.1f   printed -11588" % formation({"Na2O": 0.05, "CaO": 2, "Mg(OH)2": 1, "MgO": 2.2, "Fe2O3": 0.9, "Al2O3": 0.15, "SiO2": 7.7}, SAMPLE["III"][0]))

per_gram = {k: 1000 * h / m for k, (h, m) in SAMPLE.items()}
print("\n3. Table 5, heat of formation of the ideal formulas, for different readings of the iron subscript (kJ/mol)")
print("   Mg-actinolite, printed -12054 (from sample I)")
for iron in (0.5, 0.8):
    print("      iron %.1f, molar mass 828.14:  %.1f" % (iron, ideal(iron, per_gram["I"], 828.14)))
print("   Mg,Fe-actinolite, printed -11507 (from sample II) and -11550 (from sample III)")
for iron, m, tag in ((2, 883.49, "the printed molar mass"), (2, mass(amphibole(2)), "the molar mass of this formula"), (2.25, mass(amphibole(2.25)), "its own molar mass"), (0.8, 883.49, "the printed molar mass")):
    print("      iron %-4s with %-31s %.1f and %.1f" % (iron, tag + ":", ideal(iron, per_gram["II"], m), ideal(iron, per_gram["III"], m)))

print("\n4. Entropy: the paper adds a fixed step to tremolite (%.1f) for every iron atom put in for magnesium" % TREMOLITE_S)
print("   Mg-actinolite, printed 556.4:     step %.2f per iron atom with iron 0.5" % ((556.4 - TREMOLITE_S) / 0.5))
print("   Mg,Fe-actinolite, printed 579.0:  step %.2f with iron 2, %.2f with iron 2.25, %.2f with iron 0.8" % ((579.0 - TREMOLITE_S) / 2, (579.0 - TREMOLITE_S) / 2.25, (579.0 - TREMOLITE_S) / 0.8))

print("\n5. Gibbs energy from the printed heat of formation and entropy (kJ/mol)")
for name, iron, h, s, g in (("Mg-actinolite", 0.5, -12052, 556.4, -11327), ("Mg,Fe-actinolite", 2, -11524, 579.0, -10808)):
    # ## dG = dH - T * (S of the mineral - sum of S of its elements)
    again = h - T * (s - sum(ELEMENT_S[e] * n for e, n in amphibole(iron).items())) / 1000
    print("   %-17s %.1f   printed %d" % (name, again, g))

print("\n6. Against the straight line between OBIGT's tremolite (%.3f) and ferro-actinolite (%.3f)" % (OBIGT["tremolite"], OBIGT["ferro-actinolite"]))
step = (OBIGT["ferro-actinolite"] - OBIGT["tremolite"]) / 5
for name, iron, g in (("Mg-actinolite", 0.5, -11327), ("Mg,Fe-actinolite", 2, -10808)):
    line = OBIGT["tremolite"] + iron * step
    print("   %-17s line %.1f, paper %d: the paper is %+.1f kJ/mol from the line" % (name, line, g, g - line))
print("   per iron atom: the paper's two points %.1f, OBIGT's end members %.1f" % ((-10808 + 11327) / 1.5, step))
