"""
The 2026-12 default modules (modules drafted from a textbook / review / glossary and 3-4 papers per
topic in 'Paper Files/Documents for Module Creation'): photochemistry, radiation chemistry, discharges and gas mixtures,
extraterrestrial samples, stable isotopes, thermodynamics, computational chemistry, compartments and spectral
assignments -- 21 narrow modules. Each loads and links into a pack without problems, its columns own their names (no
module or app pack has them), its values convert from the units papers print, its formulas compute, and its trigger
words leave other topics' papers alone. No API, no network.
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PARAMETER_EXTRACTOR_NO_KEYCHAIN", "1")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import modules, packs  # noqa: E402
from parameter_extractor.stages.optional import _specs_in, stage_values  # noqa: E402

TOPIC_MODULES = {
    "photochemistry": ["light_irradiation", "photophysics"],
    "radiation chemistry": ["ionizing_radiation", "ice_analogues"],
    "discharges and gases": ["electric_discharge", "gas_mixtures"],
    "extraterrestrial samples": ["extraterrestrial_samples"],
    "stable isotopes": ["light_stable_isotopes", "metal_stable_isotopes", "isotope_fractionation"],
    "thermodynamics": ["reaction_thermodynamics", "substance_thermochemistry", "thermal_analysis", "redox_potentials"],
    "computational chemistry": ["quantum_chemistry", "molecular_dynamics"],
    "compartments": ["compartments", "compartment_transport"],
    "spectral assignments": ["mass_spectral_assignments", "vibrational_bands", "nmr_signals"],
    "chromatography": ["chromatographic_peaks"],
}
NEW = [m for ms in TOPIC_MODULES.values() for m in ms]


def _step(mid):
    return _specs_in(modules.available()[mid].folder / "stages")[mid]


def _value(mid, column, v, u, **kw):
    spec = _step(mid)
    Item, _ = spec.models()
    item = Item.model_validate({"col": column, "v": v, "u": u, "set": "S1", "q": f"{v} {u}", "src": "text",
                                "c": "high", "n": "", **kw})
    values, _notes = stage_values(spec, item)
    return values.get(column)


def test_each_module_loads_with_its_own_columns():
    avail = modules.available()
    assert set(NEW) <= set(avail), set(NEW) - set(avail)
    others = {}
    for mid, mod in avail.items():
        if mid in NEW:
            continue
        for spec in _specs_in(mod.folder / "stages").values():
            others.update({p.column: mid for p in spec.parameters})
    for pack in packs.available(include_template=True).values():
        for spec in _specs_in(pack.folder / "stages").values():
            others.update({p.column: pack.id for p in spec.parameters})
    seen = {}
    for mid in NEW:
        mod = avail[mid]
        m = mod.manifest
        assert m.covers and m.evidence.get("words"), mid
        spec = _step(mid)
        assert spec.trigger.min_hits == 3 and spec.trigger.keywords, mid      # runs only for papers about it
        assert 7 <= len(spec.parameters) <= 17, (mid, len(spec.parameters))   # narrow: one topic, one request
        listed = {c for cat in m.category_columns.values() for c in cat.get("columns", [])}
        for p in spec.parameters:
            assert p.column not in others, f"{p.column} ({mid}) is {others[p.column]}'s"
            assert p.column not in seen, f"{p.column} in {mid} and {seen[p.column]}"
            seen[p.column] = mid
            assert p.column in listed, (mid, p.column)


def test_a_pack_linking_every_new_module_checks_clean():
    from parameter_extractor import pack_editing
    from parameter_extractor.stages.optional import for_run, load_specs
    from anthropic import transform_schema
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "topics"
        shutil.copytree(packs.TEMPLATE_DIR, dest)
        m = json.loads((dest / "pack.json").read_text())
        m.update(id="topics", label="Topics", is_template=False)
        m["modules"] = list(dict.fromkeys(m.get("modules", []) + NEW))
        (dest / "pack.json").write_text(json.dumps(m, indent=2))
        problems = [p for p in pack_editing.check(pack_editing.PackDraft.load(dest)) if p.level != "note"]
        assert not problems, [(p.level, p.where, p.message) for p in problems]
        pack = packs.Pack(dest)
        specs = load_specs(pack)
        for mid in NEW:
            spec = for_run(specs[mid])
            _, Result = spec.models()
            assert json.dumps(transform_schema(Result)).count("anyOf") == 0, mid     # grammar size limit
        # core conditions a module needs reach a pack that lacks them; module formulas join the pack's
        columns = {p.column for s in specs.values() for p in s.parameters}
        assert {"initial_pressure_bar", "analysis_method"} <= columns
        formula_columns = {f["column"] for f in pack.manifest.formulas}
        assert {"gas_CH4_partial_pressure_bar", "log_equilibrium_constant", "fractionation_thousand_ln_alpha_permil",
                "band_wavenumber_per_cm"} <= formula_columns


def test_values_convert_from_the_units_papers_print():
    cases = [
        ("ionizing_radiation", "absorbed_dose_kGy", 5, "Mrad", 50.0),
        ("ionizing_radiation", "dose_rate_Gy_per_s", 2, "kGy h-1", 0.5555555556),
        ("ionizing_radiation", "g_value_umol_per_J", 1, "molecules/100 eV", 0.103642688),
        ("ionizing_radiation", "particle_energy_keV", 5, "MeV", 5000.0),
        ("light_irradiation", "irradiance_W_per_m2", 10, "mW cm−2", 100.0),
        ("light_irradiation", "photon_flux_einstein_per_s", 2, "µeinstein s-1", 2e-06),
        ("photophysics", "triplet_energy_kJ_mol", 65.5, "kcal/mol", 274.052),
        ("photophysics", "singlet_energy_kJ_mol", 2.5, "eV", 241.2133302),           # per molecule -> per mole
        ("photophysics", "molar_absorption_coefficient_per_M_per_cm", 15000, "L mol−1 cm−1", 15000),
        ("ice_analogues", "chamber_base_pressure_bar", 1e-10, "Torr", 1.33322e-13),
        ("gas_mixtures", "gas_CH4_partial_pressure_bar", 200, "mmHg", 0.266644),
        ("metal_stable_isotopes", "delta26Mg_permil", -62, "µ", -0.062),              # µ notation (ppm)
        ("light_stable_isotopes", "delta13C_permil", 28, "per mil", 28),
        ("thermal_analysis", "heating_rate_K_per_min", 10, "°C min−1", 10.0),
        ("substance_thermochemistry", "standard_molar_entropy_J_per_mol_K", 5, "cal mol-1 K-1", 20.92),
        ("quantum_chemistry", "relative_free_energy_kJ_mol", -0.01, "hartree", -26.254996),
        ("molecular_dynamics", "md_simulated_time_ns", 51, "μs", 51000.0),
        ("compartment_transport", "molecular_weight_cutoff_kDa", 70000, "Da", 70.0),
        ("compartments", "compartment_diameter_um", 589, "nm", 0.589),
        ("chromatographic_peaks", "retention_time_min", 252, "s", 4.2),
    ]
    for mid, column, v, u, expected in cases:
        got = _value(mid, column, v, u)
        assert got is not None and abs(got.value - expected) <= 1e-9 * max(1, abs(expected)), (column, u, got)
    # the reference of a potential belongs in its own column, never the unit: 'V vs SCE' isn't converted
    assert _value("redox_potentials", "redox_potential_V", -1.5, "V vs SCE") is None


def test_column_names_say_their_compound_units():
    from parameter_extractor.ingestion.observations import unit_for_column
    expected = {"heating_rate_K_per_min": "K/min", "reaction_entropy_J_per_mol_K": "J/(molK)",
                "event_heat_J_per_g": "J/g", "potential_temperature_coefficient_mV_per_K": "mV/K",
                "dose_rate_Gy_per_s": "Gy/s", "molar_absorption_coefficient_per_M_per_cm": "M-1cm-1",
                "quenching_rate_constant_per_M_per_s": "M-1s-1", "delta13C_permil": "‰",
                "md_time_step_fs": "fs", "particle_fluence_per_cm2": "cm-2",
                # older columns read as before
                "rate_constant_second_order_per_M_hr": "M-1h-1", "rate_constant_first_order_per_hr": "h-1",
                "impact_velocity_km_per_s": "km/s", "initial_temperature_C": "°C", "duration_hr": "h"}
    assert {c: unit_for_column(c) for c in expected} == expected


def test_the_formulas():
    from parameter_extractor.formulas import MISSING, evaluate
    formulas = {f["column"]: f["expression"] for mid in NEW for f in modules.available()[mid].manifest.formulas}
    assert evaluate(formulas["gas_NH3_partial_pressure_bar"], {"gas_NH3_mol_pct": 40.0, "initial_pressure_bar": 1.0}) \
        == 0.4
    assert evaluate(formulas["gas_NH3_partial_pressure_bar"], {"gas_NH3_mol_pct": 40.0}) is MISSING
    assert abs(evaluate(formulas["fractionation_thousand_ln_alpha_permil"],
                        {"fractionation_factor_alpha": 1.0005}) - 0.49988) < 1e-4
    assert evaluate(formulas["log_equilibrium_constant"], {"equilibrium_constant": 1000.0}) == 3.0
    assert evaluate(formulas["band_wavenumber_per_cm"], {"band_wavelength_um": 4.0}) == 2500.0


def test_triggers_fire_on_their_topic_not_on_others():
    """Paper-like snippets: each step's words occur 3+ times in its own topic's text and fewer than 3 times in the
    texts of the other topics."""
    texts = {
        "light_irradiation": "Samples were irradiated with blue LEDs (450 nm) in a photoreactor; the photon flux was "
                             "measured by ferrioxalate actinometry. The irradiance was 10 mW cm-2.",
        "ionizing_radiation": "Gamma radiolysis with a 60Co source at a dose rate of 0.85 Gy s-1; absorbed dose up "
                              "to 15 kGy (Fricke dosimetry). G-values are given in µmol J-1.",
        "electric_discharge": "A spark discharge from a Tesla coil ran for 2 days; sparking at 20 Hz. Electric "
                              "discharge experiments of the Miller-Urey type.",
        "extraterrestrial_samples": "The Murchison meteorite, a CM chondrite, and the CR chondrite NWA 801; meteorite "
                                    "interior chips were extracted.",
        "light_stable_isotopes": "δ13C and δ15N values (‰ vs VPDB and AIR) were measured by GC-C-IRMS; δ13C of "
                                 "glycine was +30 ‰.",
        "reaction_thermodynamics": "The Gibbs free energy ΔG of the reaction and its ΔH and ΔS from a van 't Hoff "
                                   "plot; the equilibrium constant at 25 °C.",
        "molecular_dynamics": "Molecular dynamics with the CHARMM36 force field in GROMACS, NPT ensemble, "
                              "v-rescale thermostat; 1 µs MD simulations.",
        "compartments": "Giant unilamellar vesicles (GUVs) made by electroformation; vesicle diameters of 10 µm; "
                        "the protocell membrane was POPC.",
        "nmr_signals": "1H NMR (400 MHz, D2O): chemical shift 3.55 (s, 2H); 13C NMR: 172.1; HSQC and HMBC "
                       "correlations.",
        "chromatographic_peaks": "In the HPLC chromatogram Gly-Gly eluted first; retention times and peak areas "
                                 "of each product are listed.",
    }
    for mid, text in texts.items():
        assert _step(mid).keyword_hits(text) >= 3, (mid, _step(mid).keyword_hits(text))
        for other, other_text in texts.items():
            if other != mid:
                assert _step(mid).keyword_hits(other_text) < 3, (mid, "fires on", other)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All topic module tests passed.")
