"""
Units: parse quantities as papers print them ("1 cm3", "0.5 mol dm-3",
"45 min", "130 ºC", "1 × 10-3 M") and convert them to a column's unit.

Deliberately a small explicit table rather than a general units library: paper
notation needs custom normalisation anyway, and an explicit table makes every
conversion easy to audit. Anything not in the table is NOT converted (the
caller keeps the text and flags it) -- a wrong conversion would be worse than
none.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

# canonical unit -> (dimension, factor to the dimension's base unit)
# bases: concentration mM, volume mL, time h, mass g, pressure bar, length nm,
#        flow mL/min, rate rpm, fraction %, temperature °C (offset units below)
_UNITS: Dict[str, Tuple[str, float]] = {
    "M": ("concentration", 1000.0), "mM": ("concentration", 1.0), "µM": ("concentration", 1e-3),
    "nM": ("concentration", 1e-6),
    "L": ("volume", 1000.0), "mL": ("volume", 1.0), "µL": ("volume", 1e-3), "m3": ("volume", 1e6),
    "s": ("time", 1 / 3600), "min": ("time", 1 / 60), "h": ("time", 1.0), "d": ("time", 24.0),
    "week": ("time", 168.0),
    "kg": ("mass", 1000.0), "g": ("mass", 1.0), "mg": ("mass", 1e-3), "µg": ("mass", 1e-6),
    "bar": ("pressure", 1.0), "mbar": ("pressure", 1e-3), "GPa": ("pressure", 1e4), "atm": ("pressure", 1.01325),
    "Pa": ("pressure", 1e-5), "kPa": ("pressure", 1e-2), "MPa": ("pressure", 10.0),
    "psi": ("pressure", 0.0689476), "Torr": ("pressure", 0.00133322), "mTorr": ("pressure", 1.33322e-6),
    "nm": ("length", 1.0), "µm": ("length", 1e3), "mm": ("length", 1e6), "cm": ("length", 1e7),
    "mL/min": ("flow", 1.0), "µL/min": ("flow", 1e-3), "L/min": ("flow", 1000.0), "mL/h": ("flow", 1 / 60),
    "rpm": ("rate", 1.0),
    "nt": ("residues", 1.0),          # oligomer lengths in nucleotides (longest product detected)
    # kinetics: first- and second-order rate constants, rates of change, activation energies
    "h-1": ("inverse_time", 1.0), "min-1": ("inverse_time", 60.0), "s-1": ("inverse_time", 3600.0),
    "d-1": ("inverse_time", 1 / 24),
    "M-1h-1": ("second_order", 1.0), "M-1min-1": ("second_order", 60.0), "M-1s-1": ("second_order", 3600.0),
    "mM-1h-1": ("second_order", 1000.0), "mM-1s-1": ("second_order", 3.6e6),
    "mM/h": ("conc_rate", 1.0), "M/h": ("conc_rate", 1000.0), "µM/h": ("conc_rate", 1e-3),
    "mM/min": ("conc_rate", 60.0), "µM/min": ("conc_rate", 0.06), "M/s": ("conc_rate", 3.6e6),
    "mM/s": ("conc_rate", 3600.0), "µM/s": ("conc_rate", 3.6), "nM/s": ("conc_rate", 3.6e-3),
    "kJ/mol": ("molar_energy", 1.0), "kcal/mol": ("molar_energy", 4.184), "J/mol": ("molar_energy", 1e-3),
    "%": ("fraction", 1.0),
    "mol": ("amount", 1000.0), "mmol": ("amount", 1.0), "µmol": ("amount", 1e-3), "nmol": ("amount", 1e-6),
    "°C": ("temperature", 1.0), "K": ("temperature", 1.0), "°F": ("temperature", 1.0),
    # instrument settings (the analysis step): voltages, short times, frequencies, energies,
    # wavenumbers, powers, currents, scan rates, Å
    "kV": ("voltage", 1000.0), "V": ("voltage", 1.0), "mV": ("voltage", 1e-3),
    "ms": ("time", 1 / 3.6e6), "µs": ("time", 1 / 3.6e9), "ns": ("time", 1 / 3.6e12),
    "Hz": ("frequency", 1.0), "kHz": ("frequency", 1e3), "MHz": ("frequency", 1e6), "GHz": ("frequency", 1e9),
    "eV": ("energy", 1.0), "keV": ("energy", 1e3),
    # shock and impact experiments (organics test set): GPa, velocities, energies in J, densities
    "J": ("energy", 6.241509074e18), "kJ": ("energy", 6.241509074e21), "mJ": ("energy", 6.241509074e15),
    "m/s": ("velocity", 1.0), "km/s": ("velocity", 1000.0),
    "g/cm3": ("density", 1.0), "g/mL": ("density", 1.0), "kg/m3": ("density", 1e-3),
    "cm-1": ("wavenumber", 1.0),
    "W": ("power", 1.0), "mW": ("power", 1e-3), "kW": ("power", 1e3),
    "A": ("current", 1.0), "mA": ("current", 1e-3), "µA": ("current", 1e-6),
    "mV/s": ("scan_rate", 1.0), "V/s": ("scan_rate", 1000.0),
    "Å": ("length", 0.1), "µL/min": ("flow", 1e-3),
    # the 2026-12 modules (default modules drafted from textbooks and papers per topic) -- light and ionizing
    # radiation, ices, isotopes, thermodynamics, simulations, compartments
    "fs": ("time", 1 / 3.6e18), "ps": ("time", 1 / 3.6e15),
    "MeV": ("energy", 1e6), "GeV": ("energy", 1e9),
    "nA": ("current", 1e-9),
    "Gy": ("absorbed_dose", 1.0), "kGy": ("absorbed_dose", 1e3), "MGy": ("absorbed_dose", 1e6),
    "mGy": ("absorbed_dose", 1e-3), "krad": ("absorbed_dose", 10.0), "Mrad": ("absorbed_dose", 1e4),
    "Gy/s": ("dose_rate", 1.0), "Gy/min": ("dose_rate", 1 / 60), "Gy/h": ("dose_rate", 1 / 3600),
    "kGy/h": ("dose_rate", 1000 / 3600), "kGy/s": ("dose_rate", 1e3),
    # an amount on a mass of solid (a loading: µmol of glycine adsorbed per g of clay), in mmol/g
    "mol/g": ("amount_per_mass", 1000.0), "mmol/g": ("amount_per_mass", 1.0), "µmol/g": ("amount_per_mass", 1e-3),
    "nmol/g": ("amount_per_mass", 1e-6), "µmol/mg": ("amount_per_mass", 1.0), "nmol/mg": ("amount_per_mass", 1e-3),
    "mmol/kg": ("amount_per_mass", 1e-3), "µmol/kg": ("amount_per_mass", 1e-6),
    # a mass on a mass (mg of product per g of mineral), in mg/g
    "mg/g": ("mass_per_mass", 1.0), "g/kg": ("mass_per_mass", 1.0), "µg/g": ("mass_per_mass", 1e-3),
    "µg/mg": ("mass_per_mass", 1.0), "mg/kg": ("mass_per_mass", 1e-3), "ng/g": ("mass_per_mass", 1e-6),
    "µmol/J": ("radiation_yield", 1.0), "mol/J": ("radiation_yield", 1e6),
    "molecules/100eV": ("radiation_yield", 0.103642688),     # 1 molecule per 100 eV = 0.1036 µmol/J
    "cm-2": ("per_area", 1.0), "m-2": ("per_area", 1e-4),
    "keV/µm": ("let", 1.0), "eV/nm": ("let", 1.0),
    "einstein/s": ("photon_flux", 1.0), "µeinstein/s": ("photon_flux", 1e-6), "photons/s": ("photon_flux", 1 / 6.02214076e23),
    "W/m2": ("irradiance", 1.0), "kW/m2": ("irradiance", 1e3), "mW/cm2": ("irradiance", 10.0),
    "W/cm2": ("irradiance", 1e4), "µW/cm2": ("irradiance", 0.01),
    "J/cm2": ("radiant_exposure", 1.0), "mJ/cm2": ("radiant_exposure", 1e-3), "J/m2": ("radiant_exposure", 1e-4),
    "kJ/m2": ("radiant_exposure", 0.1),
    "M-1cm-1": ("molar_absorptivity", 1.0), "m2/mol": ("molar_absorptivity", 10.0),
    "M-1": ("inverse_concentration", 1.0), "mM-1": ("inverse_concentration", 1e3), "µM-1": ("inverse_concentration", 1e6),
    "hartree": ("molar_energy", 2625.4996), "kcal/mol·": ("molar_energy", 4.184),
    "J/(molK)": ("molar_entropy", 1.0), "cal/(molK)": ("molar_entropy", 4.184),
    "J/g": ("specific_energy", 1.0), "kJ/g": ("specific_energy", 1e3), "kJ/kg": ("specific_energy", 1.0),
    "cal/g": ("specific_energy", 4.184),
    "K/min": ("heating_rate", 1.0), "°C/min": ("heating_rate", 1.0), "K/s": ("heating_rate", 60.0),
    "K/h": ("heating_rate", 1 / 60), "°C/h": ("heating_rate", 1 / 60),
    "mV/K": ("potential_temperature_coefficient", 1.0), "V/K": ("potential_temperature_coefficient", 1e3),
    "µV/K": ("potential_temperature_coefficient", 1e-3),
    "Da": ("molar_mass", 1.0), "kDa": ("molar_mass", 1e3), "MDa": ("molar_mass", 1e6), "g/mol": ("molar_mass", 1.0),
    "kg/mol": ("molar_mass", 1e3),
    "cm/s": ("velocity", 0.01),
    "µm2/s": ("diffusivity", 1.0), "cm2/s": ("diffusivity", 1e8), "m2/s": ("diffusivity", 1e12),
    "‰": ("isotope_delta", 1.0), "ε": ("isotope_delta", 0.1), "µ": ("isotope_delta", 1e-3),
}

# spellings seen in papers -> canonical unit (matched after normalise_unit_text)
_ALIASES = {
    "hr-1": "h-1", "/h": "h-1", "/hr": "h-1", "perh": "h-1", "/min": "min-1", "/s": "s-1", "sec-1": "s-1",
    "/d": "d-1", "day-1": "d-1",
    "m-1h-1": "M-1h-1", "m-1s-1": "M-1s-1", "m-1min-1": "M-1min-1", "l/mol/s": "M-1s-1", "lmol-1s-1": "M-1s-1",
    "dm3mol-1s-1": "M-1s-1", "mm-1s-1": "mM-1s-1", "mm-1h-1": "mM-1h-1",
    "mmh-1": "mM/h", "mm/hr": "mM/h", "mmol/l/h": "mM/h", "mmoll-1h-1": "mM/h", "mmin-1": "M/min",
    "ms-1": "M/s", "mol/l/s": "M/s", "moll-1s-1": "M/s", "µmmin-1": "µM/min", "µmh-1": "µM/h", "µms-1": "µM/s",
    "nms-1": "nM/s", "mmmin-1": "mM/min", "mms-1": "mM/s",
    "kjmol-1": "kJ/mol", "kj/mol": "kJ/mol", "kcalmol-1": "kcal/mol", "kcal/mol": "kcal/mol", "jmol-1": "J/mol",
    "m": "M", "mol/l": "M", "moll-1": "M", "moldm-3": "M", "mol/dm3": "M", "mol·dm-3": "M", "molar": "M",
    "mm": "mM", "mmol/l": "mM", "mmoll-1": "mM", "mmoldm-3": "mM", "millimolar": "mM",
    "µm": "µM", "umol/l": "µM", "µmol/l": "µM", "µmoldm-3": "µM", "um": "µM",
    "nm": "nM", "nmol/l": "nM",
    # an amount per millilitre is the same molar concentration a thousand times over: 1 µmol/mL = 1 mM (
    # Alargov2002's 'µmol mL-1' amino acids were left unconverted in every pack)
    "mmol/ml": "M", "mmolml-1": "M", "mmol/cm3": "M", "mmolcm-3": "M",
    "µmol/ml": "mM", "µmolml-1": "mM", "umol/ml": "mM", "umolml-1": "mM", "µmol/cm3": "mM", "µmolcm-3": "mM",
    "mol/m3": "mM", "molm-3": "mM",
    "nmol/ml": "µM", "nmolml-1": "µM", "nmol/cm3": "µM", "nmolcm-3": "µM",
    "pmol/ml": "nM", "pmolml-1": "nM",
    "l": "L", "dm3": "L", "litre": "L", "liter": "L",
    "ml": "mL", "cm3": "mL", "cc": "mL", "millilitre": "mL", "milliliter": "mL",
    "µl": "µL", "ul": "µL", "mm3": "µL", "microlitre": "µL", "microliter": "µL",
    "s": "s", "sec": "s", "secs": "s", "second": "s", "seconds": "s",
    "min": "min", "mins": "min", "minute": "min", "minutes": "min",
    "h": "h", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
    "d": "d", "day": "d", "days": "d", "week": "week", "weeks": "week",
    "kg": "kg", "g": "g", "mg": "mg", "µg": "µg", "ug": "µg",
    "bar": "bar", "mbar": "mbar", "atm": "atm", "pa": "Pa", "kpa": "kPa", "mpa": "MPa", "psi": "psi",
    "torr": "Torr", "mmhg": "Torr", "mtorr": "mTorr",
    "µm(length)": "µm", "cm": "cm",
    "ml/min": "mL/min", "mlmin-1": "mL/min", "cm3min-1": "mL/min", "cm3/min": "mL/min", "µl/min": "µL/min", "ulmin-1": "µL/min", "µlmin-1": "µL/min",
    "l/min": "L/min", "ml/h": "mL/h", "mlh-1": "mL/h",
    "rpm": "rpm", "r/min": "rpm", "r.p.m.": "rpm", "r.p.m": "rpm",
    "mol": "mol", "mole": "mol", "moles": "mol", "mmol": "mmol", "millimole": "mmol", "millimoles": "mmol",
    "µmol": "µmol", "umol": "µmol", "micromole": "µmol", "micromoles": "µmol", "nmol": "nmol",
    "%": "%", "percent": "%", "%rh": "%", "rh%": "%", "wt%": "%", "wt.%": "%", "mol%": "%", "vol%": "%",
    "atm%": "%", "at%": "%", "at.%": "%",
    "°c": "°C", "c": "°C", "degc": "°C", "oc": "°C", "celsius": "°C", "k": "K", "kelvin": "K",
    "°f": "°F", "f": "°F",
    "kv": "kV", "v": "V", "mv": "mV", "volt": "V", "volts": "V", "kilovolt": "kV", "kilovolts": "kV",
    "msec": "ms", "µsec": "µs", "us": "µs", "ns": "ns", "nsec": "ns", "nanoseconds": "ns",
    "hz": "Hz", "khz": "kHz", "mhz": "MHz", "ghz": "GHz",
    "ev": "eV", "kev": "keV", "electronvolts": "eV",
    "cm-1": "cm-1", "/cm": "cm-1", "wavenumbers": "cm-1",
    "w": "W", "mw": "mW", "kw": "kW", "watt": "W", "watts": "W",
    "a": "A", "ma": "mA", "µa": "µA", "ua": "µA",
    "mv/s": "mV/s", "mvs-1": "mV/s", "v/s": "V/s", "vs-1": "V/s",
    "å": "Å", "angstrom": "Å", "angstroms": "Å", "a°": "Å",
    "gpa": "GPa", "j": "J", "joule": "J", "joules": "J", "kj": "kJ", "mj": "mJ",
    "m/s": "m/s", "ms-1": "m/s", "m/sec": "m/s", "km/s": "km/s", "kms-1": "km/s", "km/sec": "km/s",
    # the 2026-12 modules
    "femtoseconds": "fs", "picoseconds": "ps", "psec": "ps",
    "gy": "Gy", "kgy": "kGy", "gray": "Gy", "kilogray": "kGy",
    "gy/s": "Gy/s", "gys-1": "Gy/s", "gy/min": "Gy/min", "gymin-1": "Gy/min", "gy/h": "Gy/h", "gyh-1": "Gy/h",
    "kgy/h": "kGy/h", "kgyh-1": "kGy/h", "kgy/s": "kGy/s", "kgys-1": "kGy/s",
    "µmolj-1": "µmol/J", "umol/j": "µmol/J", "µmol/j": "µmol/J", "umolj-1": "µmol/J", "molj-1": "mol/J",
    "molecules/100ev": "molecules/100eV", "molecule/100ev": "molecules/100eV", "molecules(100ev)-1": "molecules/100eV",
    "molecule(100ev)-1": "molecules/100eV", "/100ev": "molecules/100eV", "(100ev)-1": "molecules/100eV",
    "cm-2": "cm-2", "/cm2": "cm-2", "cm^-2": "cm-2", "particlescm-2": "cm-2", "ionscm-2": "cm-2",
    "electronscm-2": "cm-2", "protonscm-2": "cm-2", "moleculescm-2": "cm-2", "ions/cm2": "cm-2",
    "electrons/cm2": "cm-2", "molecules/cm2": "cm-2", "particles/cm2": "cm-2",
    "kev/µm": "keV/µm", "kevµm-1": "keV/µm", "kev/um": "keV/µm", "ev/nm": "eV/nm", "evnm-1": "eV/nm",
    "einsteins-1": "einstein/s", "einstein/s": "einstein/s", "µeinsteins-1": "µeinstein/s",
    "µeinstein/s": "µeinstein/s", "ueinstein/s": "µeinstein/s", "mol/s(photons)": "einstein/s",
    "photonss-1": "photons/s", "photons/s": "photons/s",
    "wm-2": "W/m2", "w/m2": "W/m2", "kwm-2": "kW/m2", "kw/m2": "kW/m2", "mwcm-2": "mW/cm2", "mw/cm2": "mW/cm2",
    "wcm-2": "W/cm2", "w/cm2": "W/cm2", "µwcm-2": "µW/cm2", "µw/cm2": "µW/cm2", "uw/cm2": "µW/cm2",
    "jcm-2": "J/cm2", "j/cm2": "J/cm2", "mjcm-2": "mJ/cm2", "mj/cm2": "mJ/cm2", "jm-2": "J/m2", "j/m2": "J/m2",
    "kjm-2": "kJ/m2", "kj/m2": "kJ/m2",
    "lmol-1cm-1": "M-1cm-1", "l/mol/cm": "M-1cm-1", "dm3mol-1cm-1": "M-1cm-1", "l/(molcm)": "M-1cm-1",
    "m2mol-1": "m2/mol",
    "lmol-1": "M-1", "l/mol": "M-1", "dm3mol-1": "M-1",
    "hartrees": "hartree", "eh": "hartree", "a.u.": "hartree",
    "jmol-1k-1": "J/(molK)", "jk-1mol-1": "J/(molK)", "j/mol/k": "J/(molK)", "j/(molk)": "J/(molK)",
    "j/(kmol)": "J/(molK)", "calmol-1k-1": "cal/(molK)", "calk-1mol-1": "cal/(molK)", "cal/mol/k": "cal/(molK)",
    "cal/(molk)": "cal/(molK)", "e.u.": "cal/(molK)", "eu": "cal/(molK)",
    "jg-1": "J/g", "j/g": "J/g", "kjg-1": "kJ/g", "kj/g": "kJ/g", "kjkg-1": "kJ/kg", "kj/kg": "kJ/kg",
    "mj/mg": "J/g", "calg-1": "cal/g", "cal/g": "cal/g",
    "kmin-1": "K/min", "k/min": "K/min", "°cmin-1": "°C/min", "°c/min": "°C/min", "degc/min": "°C/min",
    "c/min": "°C/min", "ks-1": "K/s", "k/s": "K/s", "kh-1": "K/h", "k/h": "K/h", "°c/h": "°C/h", "°ch-1": "°C/h",
    "mvk-1": "mV/K", "mv/k": "mV/K", "vk-1": "V/K", "v/k": "V/K", "µvk-1": "µV/K", "µv/k": "µV/K", "uv/k": "µV/K",
    "da": "Da", "dalton": "Da", "daltons": "Da", "kda": "kDa", "kilodalton": "kDa", "kilodaltons": "kDa",
    "gmol-1": "g/mol", "g/mol": "g/mol", "kgmol-1": "kg/mol", "kg/mol": "kg/mol",
    "mol/g": "mol/g", "molg-1": "mol/g", "mmol/g": "mmol/g", "mmolg-1": "mmol/g", "µmol/g": "µmol/g", "umol/g": "µmol/g", "µmolg-1": "µmol/g", "umolg-1": "µmol/g", "nmol/g": "nmol/g", "nmolg-1": "nmol/g", "µmol/mg": "µmol/mg", "umol/mg": "µmol/mg", "µmolmg-1": "µmol/mg", "umolmg-1": "µmol/mg", "nmol/mg": "nmol/mg", "nmolmg-1": "nmol/mg", "mmol/kg": "mmol/kg", "mmolkg-1": "mmol/kg", "µmol/kg": "µmol/kg", "umol/kg": "µmol/kg", "µmolkg-1": "µmol/kg", "umolkg-1": "µmol/kg", "mg/g": "mg/g", "mgg-1": "mg/g", "g/kg": "g/kg", "gkg-1": "g/kg", "µg/g": "µg/g", "ug/g": "µg/g", "µgg-1": "µg/g", "ugg-1": "µg/g", "µg/mg": "µg/mg", "ug/mg": "µg/mg", "µgmg-1": "µg/mg", "ugmg-1": "µg/mg", "mg/kg": "mg/kg", "mgkg-1": "mg/kg", "ng/g": "ng/g", "ngg-1": "ng/g",
    "cms-1": "cm/s", "cm/s": "cm/s", "cm/sec": "cm/s",
    "µm2s-1": "µm2/s", "µm2/s": "µm2/s", "um2/s": "µm2/s", "um2s-1": "µm2/s", "µm^2/s": "µm2/s",
    "cm2s-1": "cm2/s", "cm2/s": "cm2/s", "m2s-1": "m2/s", "m2/s": "m2/s",
    "permil": "‰", "permille": "‰", "‰": "‰", "o/oo": "‰", "epsilon": "ε", "εunits": "ε", "mu": "µ",
    "g/cm3": "g/cm3", "gcm-3": "g/cm3", "g/cm^3": "g/cm3", "g/cm**3": "g/cm3", "gcm**-3": "g/cm3", "g/ml": "g/mL", "kg/m3": "kg/m3", "kgm-3": "kg/m3",
}

# column unit (observations.unit_for_column) -> canonical unit
_COLUMN_UNITS = {"mM": "mM", "°C": "°C", "h": "h", "s": "s", "min": "min", "bar": "bar", "mL": "mL",
                 "µL": "µL", "g": "g", "nm": "nm", "rpm": "rpm", "K": "K", "%": "%", "mL/min": "mL/min",
                 "µm": "µm", "mm": "mm", "cm": "cm", "nt": "nt",
                 "h-1": "h-1", "M-1h-1": "M-1h-1", "mM/h": "mM/h", "kJ/mol": "kJ/mol",
                 # instrument settings (analysis_<technique>_<setting>_<unit> columns)
                 "kV": "kV", "V": "V", "ns": "ns", "Hz": "Hz", "MHz": "MHz", "eV": "eV", "cm-1": "cm-1",
                 "mW": "mW", "W": "W", "mA": "mA", "mV/s": "mV/s", "µL/min": "µL/min"}


def normalise_unit_text(text: str) -> str:
    t = text.strip()
    t = (t.replace("μ", "µ").replace("º", "°").replace("˚", "°").replace("−", "-").replace("–", "-")
          .replace("³", "3").replace("⁻", "-").replace("¹", "1").replace("·", ""))
    t = re.sub(r"\^", "", t)
    t = re.sub(r"\s+", "", t)
    return t


def canonical_unit(text: str) -> Optional[str]:
    """The canonical unit for a printed unit, or None if it isn't one we convert."""
    t = normalise_unit_text(text)
    if t in _UNITS:                      # already canonical, case-sensitive (M vs m, mM)
        return t
    low = t.lower()
    if t == "mM":
        return "mM"
    if t in ("µM", "uM"):
        return "µM"
    if t == "nM":
        return "nM"
    found = _ALIASES.get(low)
    if found is None:
        micro = _ASCII_MICRO.sub(lambda m: m.group(1) + "µ", t)
        if micro != t:                   # 'uL/min', 'uM/h', 'usec': a plain u for µ, where the µ form is known
            return canonical_unit(micro)
        bare = _WHAT_MEASURED.sub("", t)
        if bare != t and bare:           # 'µmol mL-1/sample': the unit, then what it was measured in
            return canonical_unit(bare)
        mol = _MOLE_SPELLING.fullmatch(t)
        if mol:                          # 'mmole', 'umoles', 'nmols': an amount, spelled out
            return canonical_unit(mol.group(1))
    return found


# an amount written 'mmole', 'umoles', 'µmoles', 'nmols' (the prefix kept; 'Mole' / 'moles' are in the table)
_MOLE_SPELLING = re.compile(r"([mµunp]mol)(?:e|es|s)", re.IGNORECASE)

# what a value was measured in, written after its unit ('µmol mL-1/sample', 'mM in solution', 'mg per vial'): not part
# of the unit. Spaces are already gone (normalise_unit_text)
_WHAT_MEASURED = re.compile(r"(?:/|per|in|of)(?:the|each|a)?(?:samples?|solutions?|reactions?|reactionmixtures?|"
                            r"mixtures?|aliquots?|vials?|tubes?|runs?)$", re.IGNORECASE)


# a plain 'u' written for 'µ' at the start of a unit or of the part after a '/' (F1)
_ASCII_MICRO = re.compile(r"(^|/)u(?=[A-Za-z])")

# lower-case spellings that may mean molar or metre ('5 um' -> 5 µM or 5 µm?): read in the dimension of the column
# they go into; with no column, canonical_unit's reading (mm, nm -> lengths; um -> µM)
_MOLAR_OR_METRE = {"mm": ("mM", "mm"), "um": ("µM", "µm"), "µm": ("µM", "µm"), "nm": ("nM", "nm")}


def unit_for_dimension(text: str, dimension: Optional[str]) -> Optional[str]:
    """canonical_unit, but 'mm' / 'um' / 'µm' / 'nm' are read as a concentration or a length, as `dimension` asks."""
    pair = _MOLAR_OR_METRE.get(normalise_unit_text(text or ""))
    if pair and dimension == "concentration":
        return pair[0]
    if pair and dimension == "length":
        return pair[1]
    return canonical_unit(text)


def dimension_of(unit: Optional[str]) -> Optional[str]:
    """The dimension of a canonical unit ('µM' -> 'concentration'), or None."""
    return _UNITS[unit][0] if unit in _UNITS else None


# '1,000 rpm' / '12,000 K' / '4,395,000': thousands separators (read as 1.0 rpm and 12 K before);
# '2,5 mM' (one comma, not three digits after it) stays a decimal comma
_NUMBER = r"[-+]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:[.,]\d+)?|[.,]\d+)"
_THOUSANDS = re.compile(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _number(text: str) -> float:
    """A number as matched by _NUMBER: thousands separators dropped, a decimal comma read as a point."""
    text = text.strip()
    return float(text.replace(",", "") if _THOUSANDS.fullmatch(text) else text.replace(",", "."))
_QUANTITY = re.compile(
    rf"^\s*(?P<num>{_NUMBER})\s*(?:(?:[x×*]|·)\s*10\s*(?:\^|e|E)?\s*(?P<exp>[-−–+]?\s*\d+))?\s*(?P<unit>.*?)\s*$")


_APPROX = re.compile(r"^(?:~|∼|≈|ca\.?\s|about\s|approximately\s|approx\.?\s|roughly\s|nearly\s)\s*", re.IGNORECASE)


_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")


# a unit printed with a power of ten in front: 'x10-6 g', '(×10⁻⁶ g)', '10^-3 M' (Mukhin1989's 'Gases (×10−6 g)',
# 2026-11-21: kept as an unknown unit, so the amounts went to '..._10_6_g' columns). The '×' / '^' / superscript
# makes the exponent unambiguous; a bare '10-6 g' stays unread (a lost superscript, as for values).
_UNIT_SCALE = re.compile(r"^\(?\s*(?:[x×*]\s*10\s*(?:\^|\*\*)?|10\s*(?:\^|\*\*))\s*\(?\s*([-−–+]?\s*\d+)\s*\)?\s*(.+?)\s*\)?$")


def scaled_unit(text: Optional[str]) -> Optional[Tuple[float, str]]:
    """A unit printed as a power of ten times a unit we know -> (factor, unit): a value times `factor` is in `unit`.
    Where the scaled unit has its own name that one is used, factor 1 ('×10-6 g' -> (1.0, 'µg')); otherwise the
    base unit ('×10^4 s' -> (10000.0, 's')). None for anything else."""
    t = re.sub(r"10\s*([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "10^" + m.group(1).translate(_SUPERSCRIPTS), (text or "").strip())
    m = _UNIT_SCALE.match(t)
    if not m:
        return None
    unit = canonical_unit(m.group(2))
    if unit is None or unit not in _UNITS:
        return None
    exponent = int(re.sub(r"\s", "", m.group(1)).replace("−", "-").replace("–", "-"))
    dimension, factor = _UNITS[unit]
    target = factor * 10.0 ** exponent
    named = next((u for u, (d, f) in _UNITS.items() if d == dimension and abs(f - target) <= 1e-9 * abs(target)), None)
    return (1.0, named) if named else (10.0 ** exponent, unit)


def _explicit_powers(t: str) -> str:
    """Powers of ten written out unambiguously, as '<n> × 10^<e>' (Cleaves2008's '10^-1 M' was refused,
    so Fig. 2's starting glycine never reached its rows): '10^-1 M', '10**-3 M', '10^(-2) M', '10⁻³ M', '1e-3 M',
    '2.5E+2 mg'. A bare '10-1 M' stays refused (a lost superscript: it could be ten minus one)."""
    t = re.sub(r"10\s*([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "10^" + m.group(1).translate(_SUPERSCRIPTS), t)
    t = re.sub(r"^\s*10\s*(?:\^|\*\*)\s*\(?\s*([-−–+]?\s*\d+)\s*\)?", r"1 × 10^\1", t)
    t = re.sub(r"(?<=[x×*·])\s*10\s*(?:\^|\*\*)\s*\(\s*([-−–+]?\s*\d+)\s*\)", r" 10^\1", t)
    return re.sub(r"^\s*([-+]?\d+(?:\.\d+)?)[eE]([-+]?\d+)(?![\w.])", r"\1 × 10^\2", t)


def parse_quantity(text: str, dimension: Optional[str] = None) -> Optional[Tuple[float, str]]:
    """'1 cm3' -> (1.0, 'mL'); '1 × 10-3 M' -> (0.001, 'M'). None for ranges ('1-4 h'),
    multiple quantities, or units not in the table. `dimension`: what the value should be ('length' reads
    '5 um' as 5 µm, see unit_for_dimension)."""
    if text is None:
        return None
    t = _APPROX.sub("", str(text).strip())         # '~7 GPa', 'about 100 ns': the stated (approximate) value
    t = _explicit_powers(t)
    if re.search(rf"{_NUMBER}\s*(?:-|–|to)\s*{_NUMBER}", t) and not re.search(r"10\s*[-−–]\s*\d", t):
        return None                                      # a range: no single value
    m = _QUANTITY.match(t)
    if not m:
        return None
    unit = unit_for_dimension(m.group("unit"), dimension) if m.group("unit") else None
    if unit is None:
        return None
    value = _number(m.group("num"))
    if m.group("exp"):
        value *= 10 ** int(re.sub(r"[\s−–]", lambda c: "-" if c.group() in "−–" else "", m.group("exp")))
    return value, unit


# a range as printed: '5-6 mg', '5–6 mg', '5 mg - 6 mg', '10 to 200 s', '0.1–0.5 M' (kept as
# 'low:high' in a '<name>_range_<unit>' column). Only when low < high: '10-4 M' is an OCR-lost exponent.
_RANGE = re.compile(rf"^\s*(?P<lo>{_NUMBER})\s*(?P<u1>[^\d\s\-–—~]*)\s*(?:-|–|—|~|to)\s*(?P<hi>{_NUMBER})\s*(?P<unit>.*?)\s*$")


def parse_range(text) -> Optional[Tuple[float, float, str]]:
    """'5-6 mg' -> (5.0, 6.0, 'mg'): low, high and the printed unit ('' if none); None if it isn't a
    range of two plain numbers with low < high (one unit, or the same unit after both numbers)."""
    if text is None:
        return None
    t = str(text).replace("−", "-").strip()
    m = _RANGE.match(t)
    if not m or re.search(r"[x×*]\s*10", t):
        return None
    lo, hi = (_number(m.group(k)) for k in ("lo", "hi"))
    unit, u1 = m.group("unit").strip(), m.group("u1").strip()
    if u1 and unit and normalise_unit_text(u1) != normalise_unit_text(unit):
        return None
    if not lo < hi:
        return None
    return lo, hi, unit or u1


def format_range(lo: float, hi: float) -> str:
    """How a range is written in a cell: '5:6'."""
    return f"{_tidy(lo):g}:{_tidy(hi):g}"


def range_to_column_unit(lo: float, hi: float, unit: str, column_unit: str) -> Optional[Tuple[str, str]]:
    """('lo:hi' in the column's unit, note), or None if the unit can't be converted."""
    a, b = to_column_unit(lo, unit or None, column_unit), to_column_unit(hi, unit or None, column_unit)
    if a is None or b is None:
        return None
    printed = f"{lo:g}-{hi:g} {unit}".strip()
    return format_range(a.value, b.value), (f"range, converted from '{printed}'" if a.note else "range")


# a temperature DIFFERENCE (a rise of 5600 K is a rise of 5600 °C -- not 5326.85; organics test set)
TEMPERATURE_DIFFERENCE = re.compile(r"(?:^|[\s_-])(?:increase|rise|change|difference|drop|decrease|delta|gradient|jump|"
                                    r"span|excursion|deltat|dt)(?:$|[\s_-])|ΔT", re.IGNORECASE)


def is_difference(name: str) -> bool:
    return bool(TEMPERATURE_DIFFERENCE.search(name or ""))


def convert(value: float, from_unit: str, to_unit: str, difference: bool = False) -> Optional[float]:
    """Convert between canonical units of the same dimension; None if incompatible. `difference`: a temperature
    difference (no offset)."""
    if from_unit == to_unit:
        return value
    a, b = _UNITS.get(from_unit), _UNITS.get(to_unit)
    if a is not None and b is not None and a[0] == "energy" and b[0] == "molar_energy":
        # an energy per molecule (an excited state's or orbital gap's eV) per mole: 1 eV = 96.485 kJ/mol (2026-12)
        return value * a[1] * 96.4853321 / b[1]
    if a is None or b is None or a[0] != b[0]:
        return None
    if a[0] == "temperature" and difference:
        scale = {"°F": 5 / 9}
        return value * scale.get(from_unit, 1.0) / scale.get(to_unit, 1.0)
    if a[0] == "temperature":
        c = {"°C": value, "K": value - 273.15, "°F": (value - 32) * 5 / 9}[from_unit]
        return {"°C": c, "K": c + 273.15, "°F": c * 9 / 5 + 32}[to_unit]
    return value * a[1] / b[1]


@dataclass
class Conversion:
    value: float
    note: str            # e.g. "converted from '1 cm3'" ('' if no conversion was needed)


def to_column_unit(raw, unit: Optional[str], column_unit: str, difference: bool = False) -> Optional[Conversion]:
    """Convert a value (number + unit, or text like '45 min') into a column's unit
    (as given by observations.unit_for_column). None if it can't be done safely --
    then the caller keeps the original and flags it."""
    target = _COLUMN_UNITS.get(column_unit) or (column_unit if column_unit in _UNITS else None)
    if target is None:
        return None
    dimension = dimension_of(target)
    if isinstance(raw, (int, float)):
        if unit and unit_for_dimension(unit, dimension) is None and (scaled := scaled_unit(unit)):
            out = convert(float(raw) * scaled[0], scaled[1], target, difference)       # 'x10-6 g'
            return None if out is None else Conversion(_tidy(out), f"converted from {raw:g} {unit}")
        source = unit_for_dimension(unit, dimension) if unit else None
        if source is None:
            return Conversion(float(raw), "") if not unit else None
        out = convert(float(raw), source, target, difference)
        return None if out is None else Conversion(_tidy(out), "" if source == target
                                                   else f"converted from {raw:g} {unit}")
    
    parsed = parse_quantity(str(raw), dimension)
    if parsed is None:
        try:
            return Conversion(float(str(raw).strip()), "")     # a bare number: assume the column's unit
        except ValueError:
            return None
    value, source = parsed
    out = convert(value, source, target, difference)
    if out is None:
        return None
    return Conversion(_tidy(out), f"read from '{raw}'" if source == target else f"converted from '{raw}'")


def _tidy(x: float) -> float:
    """Round away float noise (0.1 * 3 = 0.30000000000000004) without losing precision."""
    return float(f"{x:.10g}")


# ---- astronomy (stage specs of the exoplanet pack) ------------------------------------
# Kept apart from the chemistry table: "m" there is molar. Factors are the NASA Exoplanet
# Archive's own (M_J = 317.82838 M_E, R_J = 11.2089 R_E), so converted values match it.
_ASTRO: Dict[str, Tuple[str, float]] = {
    "deg": ("angle", 1.0), "rad": ("angle", 57.29577951308232), "arcsec": ("angle", 1 / 3600),
    "m/s": ("velocity", 1.0), "km/s": ("velocity", 1000.0), "cm/s": ("velocity", 0.01),
    "d": ("time", 1.0), "h": ("time", 1 / 24), "min": ("time", 1 / 1440), "yr": ("time", 365.25),
    "Myr": ("time", 365.25e6), "Gyr": ("time", 365.25e9),
    "M_E": ("mass", 1.0), "M_J": ("mass", 317.82838), "M_sun": ("mass", 332946.0487),
    "R_E": ("length", 1.0), "R_J": ("length", 11.2089), "R_sun": ("length", 109.076),
    "au": ("distance", 1.0), "pc": ("distance", 206264.806), "ly": ("distance", 63241.077),
    "K": ("temperature", 1.0), "L_sun": ("luminosity", 1.0),
    "%": ("fraction", 0.01), "fraction": ("fraction", 1.0), "ppt": ("fraction", 1e-3), "ppm": ("fraction", 1e-6),
    # insolation: Earth flux (the archive's pl_insol), the solar constant 1361 W/m2 = 1.361e6 erg/s/cm2
    "S_E": ("flux", 1.0), "W/m2": ("flux", 1 / 1361.0), "erg/s/cm2": ("flux", 1 / 1.361e6),
}
_ASTRO_ALIASES = {
    "deg": "deg", "degree": "deg", "degrees": "deg", "°": "deg", "rad": "rad", "radian": "rad", "radians": "rad",
    "arcsec": "arcsec", '"': "arcsec",
    "m/s": "m/s", "ms-1": "m/s", "m s-1": "m/s", "km/s": "km/s", "kms-1": "km/s", "cm/s": "cm/s",
    "d": "d", "day": "d", "days": "d", "h": "h", "hr": "h", "hours": "h", "min": "min",
    "yr": "yr", "year": "yr", "years": "yr", "myr": "Myr", "gyr": "Gyr",
    "mj": "M_J", "m_j": "M_J", "mjup": "M_J", "m_jup": "M_J", "jupitermass": "M_J", "mjupiter": "M_J",
    "me": "M_E", "m_e": "M_E", "mearth": "M_E", "m_earth": "M_E", "m⊕": "M_E", "earthmass": "M_E",
    "msun": "M_sun", "m_sun": "M_sun", "m⊙": "M_sun", "msol": "M_sun", "m_sol": "M_sun", "solarmass": "M_sun",
    "rj": "R_J", "r_j": "R_J", "rjup": "R_J", "r_jup": "R_J",
    "re": "R_E", "r_e": "R_E", "rearth": "R_E", "r_earth": "R_E", "r⊕": "R_E",
    "rsun": "R_sun", "r_sun": "R_sun", "r⊙": "R_sun", "rsol": "R_sun",
    "au": "au", "pc": "pc", "parsec": "pc", "ly": "ly", "k": "K", "kelvin": "K",
    "lsun": "L_sun", "l_sun": "L_sun", "l⊙": "L_sun", "lsol": "L_sun",
    "%": "%", "percent": "%", "fraction": "fraction", "fractional": "fraction", "ppt": "ppt", "ppm": "ppm",
    "s_e": "S_E", "s⊕": "S_E", "searth": "S_E", "s_earth": "S_E", "f⊕": "S_E", "fearth": "S_E",
    "earthflux": "S_E", "w/m2": "W/m2", "wm-2": "W/m2", "ergs-1cm-2": "erg/s/cm2", "erg/s/cm2": "erg/s/cm2",
    "ergcm-2s-1": "erg/s/cm2",
}
# Julian dates, with the time scale a paper may add (BJD_TDB, HJD_UTC: all days on the JD count)
_JD = r"(?:B|H|M)?JD(?:[_\s-]?(?:TDB|UTC|TT))?"
_JD_OFFSET = re.compile(rf"^{_JD}\s*[-−–]\s*([\d,]+)$", re.IGNORECASE)
_JD_PLAIN = re.compile(rf"^{_JD}$", re.IGNORECASE)
_LOG_OF = re.compile(r"^log\s*\(?\s*(.+?)\s*\)?$", re.IGNORECASE)


_SCALE = re.compile(r"^\s*(?:[x×]\s*)?10\^?\s*([+-−]?\d+)\s*")      # "10^9 erg s-1 cm-2" -> 1e9, "erg s-1 cm-2"


def _scaled(text: str) -> Tuple[float, str]:
    m = _SCALE.match(text or "")
    if m and m.end() < len(text):
        return 10.0 ** int(m.group(1).replace("−", "-")), text[m.end():]
    return 1.0, text


def astro_unit(text: str) -> Optional[str]:
    t = text.strip().replace("−", "-").replace("^", "").replace("(", "").replace(")", "")
    if t in _ASTRO:
        return t
    return _ASTRO_ALIASES.get(re.sub(r"\s+", "", t).lower()) or _ASTRO_ALIASES.get(t.lower())


def unit_slug(unit: str) -> str:
    """A unit in one spelling, for names and comparisons: 'molecules per joule', 'molecules J-1' and 'molecules/J' ->
    'molecules_per_J'; 'mg/mL' -> 'mg_per_mL'; 'g cm-3' -> 'g_per_cm3' (organics test set)."""
    unit = (unit or "").replace("µ", "u").replace("μ", "u").replace("/", " per ").replace("%", " pct ")
    unit = re.sub(r"\bjoules?\b", "J", unit, flags=re.I)
    unit = re.sub(r"\b([A-Za-z]+)\s*[-−–]\s*(\d)\b",
                  lambda m: f"per {m.group(1)}{'' if m.group(2) == '1' else m.group(2)}", unit)
    return "_".join(re.findall(r"[A-Za-z0-9]+", unit))


def convert_printed(value: float, printed: str, target: str, is_error: bool = False,
                    about: Optional[float] = None) -> Tuple[Optional[float], str]:
    """A value given in the unit as printed, in a stage parameter's unit: (value, note), or
    (None, reason). Handles Julian-date offsets ('JD-2450000' -> 'JD'; uncertainties
    aren't shifted), logarithmic targets ('L_sun' -> 'log(L_sun)'; an uncertainty needs the value
    it belongs to, `about`: log10(about + err) - log10(about), the archive's own convention), the astronomy table
    and the chemistry one. Same or empty unit: unchanged."""
    p, t = (printed or "").strip(), (target or "").strip()
    if not p or p == t or p.lower() == t.lower() or (t and unit_slug(p).lower() == unit_slug(t).lower()):
        return value, ""                    # (the same unit spelled differently: 'molecules per joule' = 'molecules/J')
    scale, rest = _scaled(p)
    if scale != 1.0 and (astro_unit(rest) or canonical_unit(rest)):     # "10^9 erg s-1 cm-2"
        out, note = convert_printed(value * scale, rest, t, is_error, about * scale if about is not None else None)
        return out, (f"{value:g} {p} -> {t}" if out is not None else note)
    if not t:                       # a dimensionless parameter: a real unit here means a misreading
        if astro_unit(p) or canonical_unit(p):
            return None, f"'{p}' given for a parameter without a unit"
        return value, ""
    if _JD_PLAIN.match(p) and _JD_PLAIN.match(t):
        return value, ""                                  # 'BJD_TDB' is already a full Julian date
    m = _JD_OFFSET.match(p)
    if m and _JD_PLAIN.match(t):
        if is_error:
            return value, ""
        offset = float(m.group(1).replace(',', ''))
        if offset >= 1e6 and value >= offset / 2:       # already a full Julian date: the offset was added
            return value, f"{value:g} is already a full Julian date (unit given as '{p}')"   # by the reader
        return float(f"{value + offset:.15g}"), f"{value:g} {p} -> {t}"   # .10g would cut 4th decimal
    m = _LOG_OF.match(t)
    if m and not _LOG_OF.match(p):
        inner = m.group(1)
        if astro_unit(p) and astro_unit(p) == astro_unit(inner) and (value > 0 or is_error):
            import math
            if is_error:
                if about is None or about <= 0 or about + value <= 0:
                    return None, "an uncertainty in linear units needs its value to become a log one"
                return (float(f"{math.log10(about + value) - math.log10(about):.10g}"),
                        f"log10({about:g} {value:+g}) - log10({about:g})")
            return float(f"{math.log10(value):.10g}"), f"log10 of {value:g} {p}"
    a, b = astro_unit(p), astro_unit(t)
    if a and b and _ASTRO[a][0] == _ASTRO[b][0]:
        out = value * _ASTRO[a][1] / _ASTRO[b][1]
        return float(f"{out:.10g}"), f"converted from {value:g} {p}"
    cb = canonical_unit(t)
    ca = unit_for_dimension(p, dimension_of(cb))
    if ca and cb:
        if is_error and _UNITS[ca][0] == "temperature" and _UNITS[cb][0] == "temperature":
            # an uncertainty is a temperature DIFFERENCE: no offset (±1 K = ±1 °C; ±9 °F = ±5 °C)
            scale = {"°F": 5 / 9}
            out = value * scale.get(ca, 1.0) / scale.get(cb, 1.0)
            return float(f"{out:.10g}"), (f"converted from {value:g} {p}" if ca != cb else "")
        if ca == cb:
            return value, ""
        out = convert(value, ca, cb)
        if out is not None:
            return float(f"{out:.10g}"), f"converted from {value:g} {p}"
    return None, f"'{p}' can't be converted to {t}"


_AMOUNT_IN_BRACKETS = re.compile(r"\s*[(\[]\s*(?:~|≈|ca\.?\s*)?(\d[\d.,]*(?:\s*[-–]\s*\d[\d.,]*)?)(\s*)([^\s)\]]+)"
                                 r"(?:\s+(?:each|total|final|in\s+total|of\s+each))?\s*[)\]](?=\s|$)")
_AMOUNT_AT_END = re.compile(r"(?:\s+(?:at|of|in|to|with))?\s+(?:~|≈)?(\d[\d.,]*)(\s*)([^\s\d][^\s]*)"
                            r"(?:\s+(?:each|total|final))?\s*$")


def without_amount(name: str) -> str:
    """A name without the amount the paper gave with it ('amino acid mixture (10 mM each)' -> 'amino acid mixture',
    'NaCl 0.5 M' -> 'NaCl', 'heating at 300 C' -> 'heating'): only a number with a unit this table knows is taken
    out -- a unit written onto its number needs two letters or more -- so '(2S)-alanine', '(12-mer)' or 'poly(A)'
    stay. The value itself is recorded with the variable; a column name doesn't repeat it."""
    def known(m) -> bool:
        unit = m.group(3)
        return canonical_unit(unit) is not None and (bool(m.group(2)) or len(unit) >= 2)
    out = _AMOUNT_IN_BRACKETS.sub(lambda m: "" if known(m) else m.group(0), name or "")
    m = _AMOUNT_AT_END.search(out)
    if m and known(m) and out[:m.start()].strip():
        out = out[:m.start()]
    return out.strip() or (name or "")
