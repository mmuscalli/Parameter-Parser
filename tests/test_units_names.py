"""
Offline tests for unit conversion (units.py), species name matching
(names.py), the normalisation pass over chemistry output, and the review
window's "Stored as" preview. No API calls.

Run with: python tests/test_units_names.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pack_facts as pf  # noqa: E402
from parameter_extractor.ingestion.normalize import normalize_chemistry
from parameter_extractor.names import closest_names, match_species
from parameter_extractor.schemas.chemistry import ChemistryExtraction, SoluteEntry
from parameter_extractor.units import convert, parse_quantity, to_column_unit


def test_parse_quantities_as_printed():
    cases = {"1 cm3": (1.0, "mL"), "0.5 mol dm-3": (0.5, "M"), "45 min": (45.0, "min"),
             "130 ºC": (130.0, "°C"), "1 × 10-3 M": (0.001, "M"), "20 µl": (20.0, "µL"),
             "300 rpm": (300.0, "rpm"), "2 cm³": (2.0, "mL"), "1.5 mol·dm⁻³": (1.5, "M"),
             "0.35 cm3 min-1": (0.35, "mL/min"), "70% RH": (70.0, "%"), "1 atm": (1.0, "atm")}
    for text, expected in cases.items():
        assert parse_quantity(text) == expected, (text, parse_quantity(text))
    for refused in ("1-4 cycles", "10–4 M", "montmorillonite", "a few hours", ""):
        assert parse_quantity(refused) is None, refused


def test_conversions():
    assert convert(45, "min", "h") == 0.75 and convert(0.5, "M", "mM") == 500
    assert abs(convert(130, "°C", "K") - 403.15) < 1e-9 and convert(1, "atm", "bar") == 1.01325
    assert convert(1, "mL", "h") is None                                   # incompatible: refused
    assert to_column_unit("45 min", None, "h").value == 0.75
    assert to_column_unit("1 cm3", None, "mL").value == 1.0
    assert to_column_unit(0.5, "mol dm-3", "mM").value == 500.0
    assert to_column_unit("300", None, "rpm").value == 300.0               # bare number: column's unit
    assert to_column_unit("montmorillonite", None, "mL") is None
    assert to_column_unit("5 g", None, "mL") is None                       # wrong dimension: refused


def test_ascii_micro_spellings():
    """A plain 'u' for 'µ' wherever the µ form is known (F1); forms that already worked unchanged."""
    from parameter_extractor.units import canonical_unit
    for printed, unit in [("uL/min", "µL/min"), ("ul/min", "µL/min"), ("uL min-1", "µL/min"), ("uM/h", "µM/h"),
                          ("uM/min", "µM/min"), ("uM s-1", "µM/s"), ("umol dm-3", "µM"), ("usec", "µs"),
                          ("uL", "µL"), ("ug", "µg"), ("umol", "µmol"), ("umol/L", "µM"), ("uM", "µM"),
                          ("uA", "µA"), ("us", "µs")]:
        assert canonical_unit(printed) == unit, (printed, canonical_unit(printed))
    assert parse_quantity("50 uL/min") == (50.0, "µL/min")
    assert to_column_unit("50 uL/min", None, "mL/min").value == 0.05
    assert canonical_unit("ug/mL") is None                 # a mass concentration: no µ form in the table either
    assert canonical_unit("unit") is None and canonical_unit("u") is None


def test_molar_or_metre_read_by_column():
    """'um', 'mm', 'nm' in lower case are read in the dimension of the column."""
    from parameter_extractor.units import canonical_unit, convert_printed
    assert to_column_unit("5 um", None, "µm").value == 5.0            # a length column: micrometres
    assert to_column_unit("5 um", None, "mM").value == 0.005          # a concentration column: micromolar
    assert to_column_unit(5, "um", "mm").value == 0.005
    assert to_column_unit("5 mm", None, "mM").value == 5.0
    assert to_column_unit("5 mm", None, "cm").value == 0.5
    assert to_column_unit("5 um", None, "h") is None                  # neither: refused
    assert to_column_unit("5 uM", None, "µm") is None                 # capital M is molar, whatever the column
    assert convert_printed(5.0, "um", "mm")[0] == 0.005 and convert_printed(5.0, "um", "mM")[0] == 0.005
    assert canonical_unit("um") == "µM" and canonical_unit("mm") == "mm"   # no column: unchanged


def test_name_matching():
    cases = {"sodium chloride": "NaCl", "NaCl(aq)": "NaCl", "calcium chloride": "CaCl2",
             "CuCl2·2H2O": "CuCl2", "CuCl₂": "CuCl2", "cupric chloride": "CuCl2", "glycine": "Gly",
             "L-alanine": "Ala", "diglycine": "Gly-Gly", "Gly-Gly-Gly": "Gly-Gly-Gly",
             "(Gly)2": "Gly-Gly", "Gly14": "(Gly)14", "dialanine": "Ala-Ala",
             "SO4 2-": "SO4-2", "ammonium chloride": "NH4Cl"}
    for name, expected in cases.items():
        got = match_species(name)
        assert got and got[0] == expected, (name, got)
    # free ions lost their template columns (initial_Ca+2_mM, ..., removed 2026-10-22): new species now
    for unmatched in ("RbCl", "Foo-Bar", "Foo", "montmorillonite", "Ca2+", "Na⁺", "HPO4^2-"):
        assert match_species(unmatched) is None, unmatched
    assert closest_names("glycineamide", ["glycinamide", "Gly"]) == ["glycinamide"]


def _entry(name, value, unit, mM, **kw):
    return SoluteEntry(name=name, in_controlled_vocab=False, phase="aq", role=kw.get("role", "initial"),
                       set_label=kw.get("set_label"), concentration_value=value, concentration_unit_raw=unit,
                       concentration_mM=mM, quote="q", source="Table 1", confidence="high")


def test_normalisation_pass():
    chem = ChemistryExtraction(paper_id="p", solutes=[
        _entry("sodium chloride", 0.5, "mol dm-3", 500.0),                 # name matched, mM fine
        _entry("glycine", 1.0, "mol dm-3", 100.0),                         # model's arithmetic wrong
        _entry("CuCl2", 25, "mM", None),                                   # mM missing -> filled
        _entry("diglycine", 2.77, "% (Gly)2", None, role="sampled"),       # %: left alone
        _entry("RbCl", 0.2, "mol dm-3", 200.0),                            # unknown name: kept
    ])
    notes = normalize_chemistry(chem)
    s = chem.solutes
    assert [x.name for x in s] == ["NaCl", "Gly", "CuCl2", "Gly-Gly", "RbCl"]
    assert s[1].concentration_mM == 1000.0 and "the model had 100 mM" in s[1].conversion_note
    assert s[2].concentration_mM == 25.0 and "computed by the pipeline" in s[2].conversion_note
    assert s[3].concentration_mM is None
    kinds = sorted(n.kind for n in notes)
    assert kinds.count("name_matched") == 3 and kinds.count("unit_corrected") == 1 and kinds.count("unit_filled") == 1
    assert normalize_chemistry(chem) == []                                  # idempotent


def test_an_amount_per_millilitre_is_a_molar_concentration():
    from parameter_extractor.units import canonical_unit, convert
    assert canonical_unit("µmol mL-1") == "mM" and canonical_unit("umol/mL") == "mM"     # Alargov2002's amino acids
    assert convert(2, canonical_unit("nmol/mL"), "mM") == 0.002 and canonical_unit("mmol/mL") == "M"


def test_power_of_ten_printed_before_a_unit():
    """'Gases (x10-6 g)' (Mukhin1989): the amounts are µg, not values of an unknown '10_6_g' unit. A bare
    '10-6 g' stays unread -- a lost superscript."""
    from parameter_extractor.ingestion.flatten_to_template import printed_measure
    from parameter_extractor.units import scaled_unit
    assert scaled_unit("\u00d710-6 g") == (1.0, "\u00b5g") and scaled_unit("(\u00d710\u207b\u2076 g)") == (1.0, "\u00b5g")
    assert scaled_unit("x10^-3 M") == (1.0, "mM") and scaled_unit("\u00d710^4 s") == (10000.0, "s")
    for unread in ("10-6 g", "g", "\u00d710-6 furlongs", ""):
        assert scaled_unit(unread) is None, unread
    chem = ChemistryExtraction(paper_id="p", solutes=[
        _entry("CO", 36.3, "\u00d710-6 g", None, role="sampled"),
        _entry("Gly", 2.5, "\u00d710-3 M", None),
        _entry("H2S", 1.6, "\u00d710^2 \u00b5g", None, role="sampled")])
    normalize_chemistry(chem)
    co, gly, h2s = chem.solutes
    assert (co.concentration_value, co.concentration_unit_raw) == (36.3, "\u00b5g") and printed_measure(co) == "ug"
    assert gly.concentration_mM == 2.5 and "read as mM" in gly.conversion_note
    assert (h2s.concentration_value, h2s.concentration_unit_raw) == (160.0, "\u00b5g")
    assert to_column_unit(250.0, "\u00d710-3 mL", "\u00b5L").value == 250.0       # a condition value too
    assert to_column_unit(5.0, "10-3 mL", "\u00b5L") is None


def test_review_preview_shows_stored_value():
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.ingestion.new_variables import VariableGroup
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.variables import NewVariable
    g = VariableGroup(kind="parameter", name="reaction volume", alias_name="reaction volume",
                      proposed_column="solvent_volume_mL",
                      values=[NewVariable(kind="parameter", name="reaction volume", value_text="1 cm3", origin="m")])
    dlg = VariableReviewDialog([g], [], VariableRegistry(None))
    dlg._show_values(0)
    assert dlg.values_table.item(0, 3).text() == "(not added)"
    dlg.set_action(0, "existing_column", "solvent_volume_mL")
    assert dlg.values_table.item(0, 3).text().startswith("1  (read from '1 cm3')")
    dlg.set_action(0, "existing_column", "duration_hr")                    # wrong dimension (a time)
    assert "not converted" in dlg.values_table.item(0, 3).text()
    assert any("can't be converted" in i for i in dlg.problems())          # blocks "Build dataset"
    g.values[0].value_text = "24 h"
    assert dlg.problems() == []


def test_an_amount_stays_out_of_a_column_name():
    """A name that carries its amount ('amino acid mixture (10 mM each)') gives a column without it; a number that
    isn't an amount with a known unit stays ('(2S)', '(12-mer)', 'poly(A)')."""
    from parameter_extractor.units import without_amount
    from parameter_extractor.ingestion.flatten_to_template import species_column
    from parameter_extractor.registry import concise_column_name
    cases = {"amino acid mixture (10 mM each)": "amino acid mixture", "NaCl 0.5 M": "NaCl", "Gly (10mM)": "Gly",
             "CaCl2 (5–10 mM)": "CaCl2", "heating at 300 C": "heating", "Mg2+ 10 mM total": "Mg2+",
             "(2S)-alanine": "(2S)-alanine", "poly(A) (12-mer)": "poly(A) (12-mer)", "Fe(III)": "Fe(III)",
             "sample 2": "sample 2", "temperature (in K)": "temperature (in K)", "5 M": "5 M"}
    for name, expected in cases.items():
        assert without_amount(name) == expected, (name, without_amount(name))
    assert species_column("initial", "amino acid mixture (10 mM each)") == "initial_amino_acid_mixture_aq_mM"
    assert species_column("sampled", "Gly-Gly") == "sampled_Gly-Gly_aq_mM"
    assert concise_column_name("heating at 300 C") == "heating"


def test_what_a_value_was_measured_in_is_not_part_of_its_unit():
    """'µmol mL-1/sample' is µmol/mL (= mM) per sample: the unit converts; the words alone, or other units, don't."""
    from parameter_extractor.units import canonical_unit, to_column_unit
    for unit in ("µmol mL-1/sample", "umol/mL/sample", "µmol mL-1 per sample", "mM in solution", "mM in the solution"):
        assert canonical_unit(unit) == "mM", unit
        assert to_column_unit(0.454, unit, "mM").value == 0.454, unit
    assert canonical_unit("µmol/sample") == "µmol"                  # an amount, not a concentration
    assert to_column_unit(0.454, "µmol/sample", "mM") is None
    for not_a_unit in ("sample", "in", "per sample", "min"):
        assert canonical_unit(not_a_unit) in (None, "min"), not_a_unit


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All unit / name tests passed.")
