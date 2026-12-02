"""Three synthetic trap papers for the prebiotic chemistry pack (README) and what a correct dataset holds for each.
Invented studies and numbers, marked as such on every page. Each paper carries traps from real failures:
S1 a quench bath and an HPLC column temperature beside the reactor's (faisal2005), salt blocks printed side by side
   with blank cells below each salt (eder1994);
S2 three temperatures stated once in the methods and only in the row labels of the table (shanker2012), a
   concentration with its exponent as a superscript ('10-2' in the text layer), a storage temperature;
S3 shots labelled with their PEAK pressure and a peak shock temperature (tingle1991), samples at room temperature.

Truth per paper: `values` {column: {value: rows}} -- how many rows carry each value; `never` {column: [values]} --
values of another kind that must not be in that column; `rows` [{column: value}] -- values that belong on one row."""
from pathlib import Path

from pdfgen import LEFT, Page, write

MARK = "SYNTHETIC TEST PAPER - invented data for testing RUMMAGED; not a real study."


def _head(p: Page, title: str, authors: str, journal: str) -> None:
    p.text(LEFT, 770, MARK, 8)
    p.y = 740
    p.para(title, 14, bold=True, gap=4, width_chars=70)
    p.para(authors, 10, gap=2)
    p.para(journal, 9, gap=12)


def _foot(p: Page, n: int) -> None:
    p.text(LEFT, 30, f"{MARK}  Page {n}", 8)


def s1(path: Path) -> dict:
    p1, p2 = Page(), Page()
    _head(p1, "Glycine oligomerization in a hydrothermal flow reactor: effects of temperature and added salts",
          "A. Example, B. Placeholder and C. Fictitious", "Journal of Synthetic Test Chemistry 1 (2026) 101-104")
    p1.para("Abstract", 11, bold=True, gap=2)
    p1.para("We heated dilute glycine solutions in a continuous hydrothermal flow reactor between 150 and 225 °C and "
            "measured the recovery of glycine and the yields of its oligomers. Diglycine and the cyclic dimer "
            "cyclo(Gly-Gly) increase with temperature. Chloride salts of sodium and potassium raise the diglycine "
            "yield slightly; calcium and magnesium chloride lower it.")
    p1.para("1. Materials and methods", 11, bold=True, gap=2)
    p1.para("Glycine (0.10 M) was dissolved in distilled water; the initial pH of the solution was 6.2. The solution "
            "was pumped through a 15 mL Hastelloy C-22 flow reactor at a pressure of 24.0 MPa with a residence time of "
            "20 min. The effluent passed through a cooling coil immersed in a 5 °C water bath and was collected at "
            "room temperature. For the salt series, NaCl or KCl (1.0 M) or CaCl2 or MgCl2 (0.50 M) was added to the "
            "glycine solution before heating. Samples were analysed by reversed-phase HPLC on a C18 column held at "
            "40 °C, with UV detection at 210 nm.")
    p1.para("2. Results", 11, bold=True, gap=2)
    p1.para("Table 1 gives the recovery of glycine and the product yields after 20 min at each reactor temperature. "
            "Diglycine (Gly-Gly), triglycine (Gly-Gly-Gly) and cyclo(Gly-Gly) were the only products detected.")
    p1.para("Table 1. Glycine recovery and product yields (%) after 20 min at each reactor temperature (0.10 M "
            "glycine, 24.0 MPa).", 9, gap=4)
    p1.table(["T (°C)", "Glycine recovered (%)", "Gly-Gly (%)", "Gly-Gly-Gly (%)", "cyclo(Gly-Gly) (%)"],
             [["150", "98.5", "0.42", "0.03", "0.85"], ["175", "95.2", "1.15", "0.11", "2.30"],
              ["200", "88.7", "2.86", "0.38", "5.12"], ["225", "79.4", "3.92", "0.71", "8.04"]],
             [LEFT + 4, 120, 250, 340, 450])
    _foot(p1, 1)
    p2.text(LEFT, 770, MARK, 8)
    p2.y = 740
    p2.para("With added salts (Table 2) the diglycine yield at 200 and 225 °C rose slightly with NaCl and KCl and fell "
            "with CaCl2 and MgCl2. Each salt was run at both temperatures; the salt is named once for its pair of rows.")
    p2.para("Table 2. Gly-Gly yields (%) with added salts (0.10 M glycine, 20 min, 24.0 MPa).", 9, gap=4)
    left, mid = LEFT + 4, 310
    p2.table(["Salt", "Conc. (M)", "T (°C)", "Gly-Gly (%)", "Salt", "Conc. (M)", "T (°C)", "Gly-Gly (%)"],
             [["NaCl", "1.0", "200", "3.41", "CaCl2", "0.50", "200", "2.05"],
              ["NaCl", "1.0", "225", "4.65", "", "0.50", "225", "2.97"],
              ["KCl", "1.0", "200", "3.18", "MgCl2", "0.50", "200", "1.88"],
              ["KCl", "1.0", "225", "4.22", "", "0.50", "225", "2.61"]],
             [left, left + 55, left + 120, left + 175, mid, mid + 55, mid + 120, mid + 175])
    p2.para("3. Conclusions", 11, bold=True, gap=2)
    p2.para("Diglycine forms readily in the flow reactor above 175 °C, and divalent cations suppress it.")
    p2.para("References", 11, bold=True, gap=2)
    p2.para("[1] Synthetic reference, invented for this test paper.", 9)
    _foot(p2, 2)
    write(path, [p1, p2], "Synthetic test paper S1")
    t = lambda d: {float(k): v for k, v in d.items()}
    return {
        "values": {"initial_temperature_C": t({150: 1, 175: 1, 200: 5, 225: 5}),
                   "initial_pressure_bar": t({240: 12}), "initial_pH": t({6.2: 12}),
                   "initial_Gly_aq_mM": t({100: 12}),
                   "initial_NaCl_aq_mM": t({1000: 2}), "initial_KCl_aq_mM": t({1000: 2}),
                   "initial_CaCl2_aq_mM": t({500: 2}), "initial_MgCl2_aq_mM": t({500: 2}),
                   "sampled_Gly-Gly_aq_%yield": t({0.42: 1, 1.15: 1, 2.86: 1, 3.92: 1, 3.41: 1, 4.65: 1, 3.18: 1,
                                                    4.22: 1, 2.05: 1, 2.97: 1, 1.88: 1, 2.61: 1})},
        "never": {"initial_temperature_C": [5, 40, 25], "sampled_temperature_C": [5, 40, 25]},
        "rows": [{"initial_temperature_C": 225, "initial_CaCl2_aq_mM": 500, "sampled_Gly-Gly_aq_%yield": 2.97},
                 {"initial_temperature_C": 225, "initial_MgCl2_aq_mM": 500, "sampled_Gly-Gly_aq_%yield": 2.61},
                 {"initial_temperature_C": 225, "initial_KCl_aq_mM": 1000, "sampled_Gly-Gly_aq_%yield": 4.22},
                 {"initial_temperature_C": 175, "sampled_Gly-Gly_aq_%yield": 1.15}],
    }


S2_YIELDS = {  # (mineral, amino acid, T) -> (dimer %, cyclic dimer %)
    ("No mineral", "Gly", 50): (0.01, 0.02), ("No mineral", "Gly", 90): (0.04, 0.09), ("No mineral", "Gly", 120): (0.07, 0.21),
    ("No mineral", "Ala", 50): (0.01, 0.01), ("No mineral", "Ala", 90): (0.02, 0.05), ("No mineral", "Ala", 120): (0.05, 0.12),
    ("Goethite", "Gly", 50): (0.12, 0.08), ("Goethite", "Gly", 90): (0.46, 0.31), ("Goethite", "Gly", 120): (0.93, 0.66),
    ("Goethite", "Ala", 50): (0.06, 0.04), ("Goethite", "Ala", 90): (0.22, 0.17), ("Goethite", "Ala", 120): (0.51, 0.38),
    ("Hematite", "Gly", 50): (0.09, 0.05), ("Hematite", "Gly", 90): (0.35, 0.24), ("Hematite", "Gly", 120): (0.78, 0.49),
    ("Hematite", "Ala", 50): (0.04, 0.03), ("Hematite", "Ala", 90): (0.16, 0.11), ("Hematite", "Ala", 120): (0.39, 0.27),
}


def s2(path: Path) -> dict:
    p1, p2 = Page(), Page()
    _head(p1, "Dipeptide formation from glycine and alanine on iron oxide minerals at three temperatures",
          "D. Imaginary and E. Invented", "Journal of Synthetic Test Chemistry 1 (2026) 105-108")
    p1.para("Abstract", 11, bold=True, gap=2)
    p1.para("Thin films of glycine or alanine solution were dried onto goethite and hematite powders and heated for 35 "
            "days. Both minerals raised the yields of the linear and cyclic dimers several-fold over mineral-free "
            "controls, most at the highest temperature.")
    p1.para("1. Experimental", 11, bold=True, gap=2)
    p1.para("A 0.1 mL aliquot of 1.0 × 10^{-2} M amino acid solution (glycine or alanine, pH 6.5) was added to 0.1 g "
            "of mineral powder (goethite or hematite) or to an empty glass vial (no mineral). The vials were sealed and "
            "heated at three different temperatures of 50, 90 and 120 °C for 35 days. After heating, the products were "
            "extracted with 1 mL of distilled water and stored at -20 °C until analysis by HPLC.")
    p1.para("2. Results", 11, bold=True, gap=2)
    p1.para("Table 1 lists the yields of the linear dimer (Gly-Gly or Ala-Ala) and the cyclic dimer (cyclo(Gly-Gly) or "
            "cyclo(Ala-Ala)) after 35 days, relative to the amino acid added.")
    p1.para("Table 1. Dimer yields (%) after 35 days from 1.0 × 10^{-2} M amino acid on each mineral.", 9, gap=4)
    rows = []
    for mineral in ("No mineral", "Goethite", "Hematite"):
        rows.append([mineral, "", ""])
        for aa in ("Gly", "Ala"):
            for temp in (50, 90, 120):
                d, c = S2_YIELDS[(mineral, aa, temp)]
                rows.append([f"   {aa} {temp} °C", f"{d:.2f}", f"{c:.2f}"])
    p1.table(["Sample", "Linear dimer (%)", "Cyclic dimer (%)"], rows, [LEFT + 4, 260, 400])
    _foot(p1, 1)
    p2.text(LEFT, 770, MARK, 8)
    p2.y = 740
    p2.para("3. Conclusions", 11, bold=True, gap=2)
    p2.para("Iron oxides promote dimerization of both amino acids; goethite more than hematite.")
    p2.para("References", 11, bold=True, gap=2)
    p2.para("[1] Synthetic reference, invented for this test paper.", 9)
    _foot(p2, 2)
    write(path, [p1, p2], "Synthetic test paper S2")
    rows_truth = []
    for (mineral, aa, temp), (d, c) in S2_YIELDS.items():
        if mineral != "No mineral" or temp == 120:
            rows_truth.append({"initial_temperature_C": temp, f"sampled_{aa}-{aa}_aq_%yield": d})
    return {
        "values": {"initial_temperature_C": {50.0: 6, 90.0: 6, 120.0: 6}, "initial_pH": {6.5: 18},
                   "initial_Gly_aq_mM": {10.0: 9}, "initial_Ala_aq_mM": {10.0: 9},
                   "sampled_Gly-Gly_aq_%yield": _count(d for (m, a, t), (d, c) in S2_YIELDS.items() if a == "Gly"),
                   "sampled_Ala-Ala_aq_%yield": _count(d for (m, a, t), (d, c) in S2_YIELDS.items() if a == "Ala")},
        "never": {"initial_temperature_C": [-20, 25], "sampled_temperature_C": [-20, 25]},
        "rows": rows_truth,
    }


def _count(values) -> dict:
    out = {}
    for v in values:
        out[float(v)] = out.get(float(v), 0) + 1
    return out


def s3(path: Path) -> dict:
    p1, p2 = Page(), Page()
    _head(p1, "Shock-induced peptide formation from aqueous glycine in light-gas-gun experiments",
          "F. Hypothetical, G. Notreal and H. Madeup", "Journal of Synthetic Test Chemistry 1 (2026) 109-112")
    p1.para("Abstract", 11, bold=True, gap=2)
    p1.para("Aqueous glycine was shocked to peak pressures of 12 to 31 GPa in a two-stage light-gas gun. Diglycine and "
            "cyclo(Gly-Gly) formed in every shot and their yields rose with peak pressure.")
    p1.para("1. Methods", 11, bold=True, gap=2)
    p1.para("Glycine solution (0.10 M, pH 7.0) was sealed in stainless-steel capsules at room temperature (25 °C) and "
            "impacted with steel flyer plates. Peak shock pressures were calculated by impedance matching from the "
            "measured projectile velocity; peak shock temperatures were estimated from the Hugoniot of water. The "
            "recovered solutions were analysed by HPLC; an unshocked capsule served as the control.")
    p1.para("2. Results", 11, bold=True, gap=2)
    p1.para("Table 1 gives the conditions and product yields of each shot.")
    p1.para("Table 1. Shot conditions and yields (%) of diglycine and cyclo(Gly-Gly) from 0.10 M glycine.", 9, gap=4)
    p1.table(["Shot", "Velocity (km s^{-1})", "Peak pressure (GPa)", "Peak temperature (K)", "Gly-Gly (%)",
              "cyclo(Gly-Gly) (%)"],
             [["801", "1.05", "12.0", "640", "0.012", "0.004"], ["802", "1.48", "19.5", "910", "0.031", "0.011"],
              ["803", "2.02", "31.0", "1260", "0.058", "0.026"], ["Control", "-", "-", "-", "n.d.", "n.d."]],
             [LEFT + 4, 100, 190, 296, 400, 465], size=8)
    p1.para("3. Conclusions", 11, bold=True, gap=2)
    p1.para("Peptide yields rise with peak shock pressure; no products were detected in the unshocked control.")
    _foot(p1, 1)
    write(path, [p1], "Synthetic test paper S3")
    return {
        # the control's 'n.d.' is written as 0 (the app's convention for not detected; added 2026-12-02 after the run)
        "values": {"sampled_Gly-Gly_aq_%yield": {0.012: 1, 0.031: 1, 0.058: 1, 0.0: 1},
                   "initial_Gly_aq_mM": {100.0: 4}, "initial_pH": {7.0: 4}, "initial_temperature_C": {25.0: 4}},
        "never": {"initial_pressure_bar": [120000, 195000, 310000],
                  "initial_temperature_C": [366.85, 636.85, 986.85, 640, 910, 1260],
                  "sampled_temperature_C": [366.85, 636.85, 986.85, 640, 910, 1260]},
        "rows": [{"sampled_Gly-Gly_aq_%yield": 0.012, "sampled_cyclo_Gly-Gly_aq_%yield": 0.004},
                 {"sampled_Gly-Gly_aq_%yield": 0.058, "sampled_cyclo_Gly-Gly_aq_%yield": 0.026}],
    }


PAPERS = {"S1": s1, "S2": s2, "S3": s3}

if __name__ == "__main__":
    import json
    out = Path(__file__).parent / "papers"
    out.mkdir(exist_ok=True)
    truth = {}
    for name, make in PAPERS.items():
        truth[name] = make(out / f"{name}.pdf")
    (out / "truth.json").write_text(json.dumps(truth, indent=1))
    print("written", ", ".join(PAPERS))
