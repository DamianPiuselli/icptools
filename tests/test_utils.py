"""Unit tests for canonical shared analytical helpers in icptools.utils."""

import math

import pytest

from icptools.models import Analyte, Batch, Sample, SampleMatrix, SampleType
from icptools.utils import (
    assign_internal_standards,
    compute_sample_loq_and_value,
    format_loq_value,
    get_loq_format_and_decimals,
    resolve_duplicate_parent,
)


def test_assign_internal_standards_gas_mass_and_atomic_fallback() -> None:
    batch = Batch(name="ISTD_Pairing")
    batch.add_analyte(Analyte("Cr52", "Cr", 52, gas_mode="He"))
    batch.add_analyte(Analyte("Pb208", "Pb", 208, gas_mode="No Gas"))
    batch.add_analyte(Analyte("Fe 238.204", "Fe", 0))  # OES mass==0 -> atomic mass ~55.85
    batch.add_analyte(Analyte("Sc45", "Sc", 45, is_internal_standard=True, gas_mode="He"))
    batch.add_analyte(Analyte("Bi209", "Bi", 209, is_internal_standard=True, gas_mode="No Gas"))

    # mutate=False should not touch batch.analyte_to_is
    preview = assign_internal_standards(batch, overwrite=True, mutate=False)
    assert preview["Cr52"] == "Sc45"
    assert preview["Pb208"] == "Bi209"
    assert preview["Fe 238.204"] == "Sc45"
    assert batch.analyte_to_is == {}

    # mutate=True with explicit override
    assigned = assign_internal_standards(batch, is_mapping={"Cr52": "Bi209"}, overwrite=True, mutate=True)
    assert assigned["Cr52"] == "Bi209"
    assert batch.analyte_to_is["Cr52"] == "Bi209"
    assert batch.analyte_to_is["Pb208"] == "Bi209"


def test_resolve_duplicate_parent_patterns() -> None:
    batch = Batch(name="DUP_Pairs")
    s_alpha = Sample("RIV_1", SampleType.UNKNOWN, sample_name="RIVER ALPHA")
    s_beta = Sample("RIV_2", SampleType.DUPLICATE, sample_name="RIVER BETA")
    s_base = Sample("W01", SampleType.UNKNOWN, sample_name="W01")
    s_dup = Sample("W01_DUP", SampleType.DUPLICATE, sample_name="W01_DUP")
    s_1a = Sample("1a", SampleType.UNKNOWN, sample_name="1a")
    s_1b = Sample("1b", SampleType.DUPLICATE, sample_name="1b")
    s_dash_a = Sample("S-1-a", SampleType.UNKNOWN, sample_name="S-1-a")
    s_dash_b = Sample("S-1-b", SampleType.DUPLICATE, sample_name="S-1-b")
    s_explicit = Sample("EXP_DUP", SampleType.DUPLICATE, parent_sample_id="W01")

    for s in (s_alpha, s_beta, s_base, s_dup, s_1a, s_1b, s_dash_a, s_dash_b, s_explicit):
        batch.add_sample(s)

    assert resolve_duplicate_parent(batch, s_beta) is s_alpha
    assert resolve_duplicate_parent(batch, s_dup) is s_base
    assert resolve_duplicate_parent(batch, s_1b) is s_1a
    assert resolve_duplicate_parent(batch, s_dash_b) is s_dash_a
    assert resolve_duplicate_parent(batch, s_explicit) is s_base


def test_loq_computation_and_formatting_across_matrices() -> None:
    fmt, dec = get_loq_format_and_decimals(0.05)
    assert fmt == "0.00"
    assert dec == 2
    fmt3, dec3 = get_loq_format_and_decimals(0.005)
    assert fmt3 == "0.000"
    assert dec3 == 3

    # Liquid mg/L
    liq = Sample("L1", SampleType.UNKNOWN, matrix=SampleMatrix.LIQUID, dilution_factor=10.0)
    liq.final_concentrations["Na23"] = 5000.0  # ug/L -> 5.00 mg/L
    val, s_loq, d = compute_sample_loq_and_value(liq, "Na23", 1.0, "mg/L")
    assert val == pytest.approx(5.0)
    assert s_loq == pytest.approx(0.01)
    assert format_loq_value(val, s_loq, d) == "5.00"

    # Solid % w/w: ((0.5 ug/L * 0.05 L) / 0.5 g) = 0.05 mg/kg -> 5e-6 % w/w
    sol = Sample("S1", SampleType.UNKNOWN, matrix=SampleMatrix.SOLID, mass=0.5, final_volume=50.0, percent_humidity=0.0)
    sol.final_concentrations["Fe56"] = 25000.0  # mg/kg -> 2.50 % w/w
    val_s, s_loq_s, d_s = compute_sample_loq_and_value(sol, "Fe56", 0.5, "% w/w")
    assert val_s == pytest.approx(2.5)
    assert s_loq_s == pytest.approx(5e-6)
    assert format_loq_value(val_s, s_loq_s, d_s) == "2.50"

    # Film mg (< LoQ)
    flm = Sample("F1", SampleType.UNKNOWN, matrix=SampleMatrix.FILM, final_volume=50.0, dilution_factor=2.0)
    flm.final_concentrations["Pb208"] = 0.001  # ug -> 0.000001 mg
    val_f, s_loq_f, d_f = compute_sample_loq_and_value(flm, "Pb208", 0.2, "mg")
    assert s_loq_f == pytest.approx(0.00002)
    assert format_loq_value(val_f, s_loq_f, d_f).startswith("< ")
    assert format_loq_value(math.nan, 0.1, 2) == "< 0.10"
