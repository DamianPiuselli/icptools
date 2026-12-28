"""Canonical shared analytical helpers for ISTD pairing, duplicate matching, and LoQ formatting."""

import math
import re
from typing import Dict, Optional, Tuple

import numpy as np

from .models import Analyte, Batch, Sample, SampleMatrix

STANDARD_ATOMIC_MASS: Dict[str, float] = {
    "Li": 6.94,
    "Be": 9.01,
    "B": 10.81,
    "Na": 22.99,
    "Mg": 24.31,
    "Al": 26.98,
    "Si": 28.09,
    "P": 30.97,
    "S": 32.06,
    "K": 39.10,
    "Ca": 40.08,
    "Sc": 44.96,
    "Ti": 47.87,
    "V": 50.94,
    "Cr": 52.00,
    "Mn": 54.94,
    "Fe": 55.85,
    "Co": 58.93,
    "Ni": 58.69,
    "Cu": 63.55,
    "Zn": 65.38,
    "Ga": 69.72,
    "Ge": 72.63,
    "As": 74.92,
    "Se": 78.97,
    "Rb": 85.47,
    "Sr": 87.62,
    "Y": 88.91,
    "Zr": 91.22,
    "Mo": 95.95,
    "Rh": 102.91,
    "Pd": 106.42,
    "Ag": 107.87,
    "Cd": 112.41,
    "In": 114.82,
    "Sn": 118.71,
    "Sb": 121.76,
    "Te": 127.60,
    "Cs": 132.91,
    "Ba": 137.33,
    "La": 138.91,
    "Ce": 140.12,
    "Nd": 144.24,
    "Eu": 151.96,
    "Gd": 157.25,
    "Tb": 158.93,
    "Ho": 164.93,
    "Lu": 174.97,
    "Hf": 178.49,
    "Ta": 180.95,
    "W": 183.84,
    "Re": 186.21,
    "Ir": 192.22,
    "Pt": 195.08,
    "Au": 196.97,
    "Hg": 200.59,
    "Tl": 204.38,
    "Pb": 207.20,
    "Bi": 208.98,
    "Th": 232.04,
    "U": 238.03,
}


def _effective_mass(analyte: Analyte) -> float:
    if analyte.mass and float(analyte.mass) > 0.0:
        return float(analyte.mass)
    return STANDARD_ATOMIC_MASS.get(str(analyte.element).strip().capitalize(), 0.0)


def assign_internal_standards(
    batch: Batch,
    is_mapping: Optional[Dict[str, str]] = None,
    *,
    overwrite: bool = True,
    mutate: bool = True,
) -> Dict[str, str]:
    """
    Assigns the best available internal standard for every quantitative analyte in ``batch``.

    Priority:
    1. Explicit ``is_mapping`` entry matching ``analyte.name`` or ``analyte.element``.
    2. ISTD sharing the same ``gas_mode`` (case-insensitive) when present.
    3. Nearest isotope/atomic mass (falling back to ``STANDARD_ATOMIC_MASS`` when ``mass == 0``).
    4. First available ISTD.
    """
    istds = [a for a in batch.analytes.values() if a.is_internal_standard]
    if not istds:
        return {}

    assignments: Dict[str, str] = {}
    for name, analyte in batch.analytes.items():
        if analyte.is_internal_standard:
            continue
        if not overwrite and name in batch.analyte_to_is:
            assignments[name] = batch.analyte_to_is[name]
            continue

        chosen: Optional[str] = None
        if is_mapping:
            target = is_mapping.get(name) or is_mapping.get(analyte.element)
            if target and target in batch.analytes:
                chosen = target

        if chosen is None:
            same_gas = (
                [i for i in istds if i.gas_mode and i.gas_mode.lower() == analyte.gas_mode.lower()]
                if analyte.gas_mode
                else []
            )
            candidates = same_gas if same_gas else istds
            target_mass = _effective_mass(analyte)
            with_mass = [i for i in candidates if _effective_mass(i) > 0.0]
            if target_mass > 0.0 and with_mass:
                best = min(with_mass, key=lambda i: abs(_effective_mass(i) - target_mass))
                chosen = best.name
            else:
                chosen = candidates[0].name

        assignments[name] = chosen
        if mutate:
            batch.analyte_to_is[name] = chosen

    return assignments


def resolve_duplicate_parent(batch: Batch, sample: Sample) -> Optional[Sample]:
    """
    Resolves the parent sample for a duplicate (``DUP``) sample using:
    1. Explicit ``sample.parent_sample_id``.
    2. ``ALPHA`` / ``BETA`` pairing (e.g. ``LUJ004 BETA`` -> ``LUJ004 ALPHA``).
    3. ``_dup`` / `` dup`` / ``(dup)`` suffixes (e.g. ``WATER_01_DUP`` -> ``WATER_01``).
    4. ``<base>b`` / ``<base>-b`` -> ``<base>a`` / ``<base>-a`` replicate pairs (e.g. ``1b`` -> ``1a``, ``1-b`` -> ``1-a``).
    """
    if sample.parent_sample_id:
        return batch.get_sample(sample.parent_sample_id)

    name = (sample.sample_name or sample.sample_id).strip()
    low_name = name.lower()
    low_id = sample.sample_id.strip().lower()

    if " beta" in low_name:
        alpha_name = low_name.replace(" beta", " alpha")
        return next(
            (s for s in batch.samples if not s.excluded and (s.sample_name or "").strip().lower() == alpha_name),
            None,
        )
    if low_id.endswith("_beta"):
        alpha_id = low_id[:-5] + "_alpha"
        return next(
            (s for s in batch.samples if not s.excluded and s.sample_id.strip().lower() == alpha_id),
            None,
        )

    for candidate_str in (low_id, low_name):
        m_dup = re.match(r"^(.+?)(?:[\s_-]*\(?\s*dup\s*\)?)$", candidate_str)
        if m_dup:
            base = m_dup.group(1).strip()
            found = next(
                (
                    s
                    for s in batch.samples
                    if s.sample_id != sample.sample_id
                    and not s.excluded
                    and (s.sample_id.strip().lower() == base or (s.sample_name or "").strip().lower() == base)
                ),
                None,
            )
            if found is not None:
                return found

    for candidate_str in (low_name, low_id):
        m_ab = re.match(r"^(.+?[-_]?)b$", candidate_str)
        if m_ab and len(m_ab.group(1)) >= 1:
            alpha_cand = f"{m_ab.group(1)}a"
            found = next(
                (
                    s
                    for s in batch.samples
                    if s.sample_id != sample.sample_id
                    and not s.excluded
                    and (
                        s.sample_id.strip().lower() == alpha_cand or (s.sample_name or "").strip().lower() == alpha_cand
                    )
                ),
                None,
            )
            if found is not None:
                return found

    return None


def get_loq_format_and_decimals(loq_val: Optional[float]) -> Tuple[str, int]:
    """Returns number format string (e.g. '0.00' or '0.000') and integer decimals based on LoQ."""
    if loq_val is None or loq_val <= 0:
        return "0.00", 2
    try:
        mag = -int(math.floor(math.log10(loq_val)))
        decimals = max(2, mag)
    except (ValueError, OverflowError):
        decimals = 2
    return "0." + "0" * decimals, decimals


def compute_sample_loq_and_value(
    sample: Sample,
    analyte: str,
    instrument_loq: float,
    target_unit: str,
) -> Tuple[float, float, int]:
    """
    Computes ``(final_value, sample_loq, decimals)`` for ``sample`` and ``analyte``
    in ``target_unit``, handling ``LIQUID`` (``ug/L``, ``mg/L``), ``SOLID`` (``mg/kg``,
    ``g/kg``, ``% w/w``), and ``FILM`` (``ug``, ``mg``) uniformly.
    """
    _, decimals = get_loq_format_and_decimals(instrument_loq)
    raw_final = float(sample.final_concentrations.get(analyte, float("nan")))

    if sample.matrix == SampleMatrix.SOLID:
        scale = 0.001 if target_unit == "g/kg" else (0.0001 if target_unit == "% w/w" else 1.0)
        s_loq = ((instrument_loq * (sample.final_volume / 1000.0) * sample.dilution_factor) / sample.dry_mass) * scale
        return raw_final * scale, s_loq, decimals

    if sample.matrix == SampleMatrix.FILM:
        scale = 0.001 if target_unit == "mg" else 1.0
        s_loq = (instrument_loq * (sample.final_volume / 1000.0) * sample.dilution_factor) * scale
        return raw_final * scale, s_loq, decimals

    scale = 0.001 if target_unit == "mg/L" else 1.0
    s_loq = instrument_loq * sample.dilution_factor * scale
    return raw_final * scale, s_loq, decimals


def format_loq_value(val: float, sample_loq: float, decimals: int) -> str:
    """Formats a concentration cell as ``'< LoQ'`` when below ``sample_loq`` or NaN."""
    if np.isnan(val) or val < sample_loq:
        return f"< {sample_loq:.{decimals}f}"
    return f"{val:.{decimals}f}"
