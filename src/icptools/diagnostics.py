"""Structured ICP-MS / ICP-OES analytical diagnostics (strictly typed)."""

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple

import pandas as pd

from .models import Batch, Sample, SampleType
from .pipeline import Processor

Severity = Literal["info", "warning", "error"]
Category = Literal["istd", "calibration", "rsd", "range", "blank", "duplicate", "prep"]

DIAGNOSTIC_COLUMNS: List[str] = [
    "Severity",
    "Category",
    "Code",
    "Sample ID",
    "Analyte",
    "Value",
    "Threshold",
    "Message",
]


@dataclass
class DiagnosticAlert:
    """Single actionable analytical diagnostic alert emitted for a batch."""

    code: str
    severity: Severity
    category: Category
    sample_id: Optional[str]
    analyte: Optional[str]
    message: str
    value: Optional[float] = None
    threshold: Optional[float] = None


def _resolve_duplicate_parent(batch: Batch, sample: Sample) -> Optional[Sample]:
    if sample.parent_sample_id:
        return batch.get_sample(sample.parent_sample_id)

    name = sample.sample_name or sample.sample_id
    low_name = name.lower()
    if " beta" in low_name:
        alpha_name = low_name.replace(" beta", " alpha")
        return next(
            (s for s in batch.samples if not s.excluded and (s.sample_name or "").lower() == alpha_name),
            None,
        )
    if sample.sample_id.lower().endswith("_dup"):
        base_id = sample.sample_id[:-4]
        return batch.get_sample(base_id)
    if "_dup" in sample.sample_id.lower():
        base_id = sample.sample_id.lower().replace("_dup", "")
        return next(
            (s for s in batch.samples if not s.excluded and s.sample_id.lower() == base_id),
            None,
        )
    return None


def run_diagnostics(
    batch: Batch,
    processor: Optional[Processor] = None,
    *,
    is_limits: Tuple[float, float] = (70.0, 120.0),
    max_rsd_pct: float = 10.0,
    min_r2: float = 0.995,
    max_cal_re_pct: float = 15.0,
    max_low_std_re_pct: float = 20.0,
    instrument_loqs: Optional[Dict[str, float]] = None,
) -> List[DiagnosticAlert]:
    """
    Runs non-destructive analytical quality diagnostics across active (non-excluded)
    samples and optional fitted calibration models.
    """
    alerts: List[DiagnosticAlert] = []
    is_low, is_high = is_limits
    cal_models = processor.calibration_models if processor is not None else {}

    # 1. Sample-level checks (ISTD recovery, CPS RSD, over-range, high MBLK, unpaired DUP)
    for sample in batch.samples:
        if sample.excluded:
            continue

        # ISTD recovery
        for is_name, rec in sample.is_recovery.items():
            if rec < 50.0 or rec > 150.0:
                alerts.append(
                    DiagnosticAlert(
                        code="ISTD_RECOVERY_OUT_OF_RANGE",
                        severity="error",
                        category="istd",
                        sample_id=sample.sample_id,
                        analyte=is_name,
                        value=float(rec),
                        threshold=50.0 if rec < 50.0 else 150.0,
                        message=(
                            f"Critical ISTD suppression/enhancement for {is_name} in "
                            f"'{sample.display_name}': {rec:.1f}% (critical bounds 50–150%)."
                        ),
                    )
                )
            elif rec < is_low or rec > is_high:
                alerts.append(
                    DiagnosticAlert(
                        code="ISTD_RECOVERY_OUT_OF_RANGE",
                        severity="warning",
                        category="istd",
                        sample_id=sample.sample_id,
                        analyte=is_name,
                        value=float(rec),
                        threshold=is_low if rec < is_low else is_high,
                        message=(
                            f"ISTD recovery out of limits for {is_name} in "
                            f"'{sample.display_name}': {rec:.1f}% (limits {is_low:.0f}–{is_high:.0f}%)."
                        ),
                    )
                )

        # High CPS RSD
        for analyte_name, rsd in sample.raw_rsds.items():
            if sample.raw_intensities.get(analyte_name, 0.0) > 0.0 and rsd > max_rsd_pct:
                alerts.append(
                    DiagnosticAlert(
                        code="HIGH_CPS_RSD",
                        severity="warning",
                        category="rsd",
                        sample_id=sample.sample_id,
                        analyte=analyte_name,
                        value=float(rsd),
                        threshold=float(max_rsd_pct),
                        message=(
                            f"High CPS RSD for {analyte_name} in '{sample.display_name}': "
                            f"{rsd:.1f}% (> {max_rsd_pct:.1f}%)."
                        ),
                    )
                )

        # Over-range unknowns (> Max Std)
        if sample.sample_type == SampleType.UNKNOWN and cal_models:
            for analyte_name, model in cal_models.items():
                if not model.fit_successful or model.max_std_conc <= 0.0:
                    continue
                conc = sample.instrument_concentrations.get(analyte_name)
                if conc is not None and conc > model.max_std_conc:
                    alerts.append(
                        DiagnosticAlert(
                            code="SAMPLE_OVER_RANGE",
                            severity="warning",
                            category="range",
                            sample_id=sample.sample_id,
                            analyte=analyte_name,
                            value=float(conc),
                            threshold=float(model.max_std_conc),
                            message=(
                                f"Sample '{sample.display_name}' exceeds max calibration standard for "
                                f"{analyte_name}: {conc:.2f} > {model.max_std_conc:.2f} ug/L. Consider diluting."
                            ),
                        )
                    )

        # High method blank (>= Instrument LoQ)
        if sample.sample_type == SampleType.METHOD_BLANK and instrument_loqs:
            for analyte_name, loq in instrument_loqs.items():
                conc = sample.instrument_concentrations.get(analyte_name)
                if conc is not None and conc >= loq:
                    alerts.append(
                        DiagnosticAlert(
                            code="HIGH_METHOD_BLANK",
                            severity="warning",
                            category="blank",
                            sample_id=sample.sample_id,
                            analyte=analyte_name,
                            value=float(conc),
                            threshold=float(loq),
                            message=(
                                f"Method blank '{sample.display_name}' for {analyte_name} is at or above "
                                f"LoQ: {conc:.3f} >= {loq:.3f} ug/L."
                            ),
                        )
                    )

        # Unpaired duplicates
        is_dup = sample.sample_type == SampleType.DUPLICATE
        if is_dup and _resolve_duplicate_parent(batch, sample) is None:
            alerts.append(
                DiagnosticAlert(
                    code="UNPAIRED_DUPLICATE",
                    severity="info",
                    category="duplicate",
                    sample_id=sample.sample_id,
                    analyte=None,
                    value=None,
                    threshold=None,
                    message=f"Duplicate '{sample.display_name}' has no matching parent sample for RPD calculation.",
                )
            )

    # 2. Calibration-level checks
    for analyte_name, model in cal_models.items():
        if not model.fit_successful:
            alerts.append(
                DiagnosticAlert(
                    code="CAL_FIT_FAILED",
                    severity="error",
                    category="calibration",
                    sample_id=None,
                    analyte=analyte_name,
                    value=None,
                    threshold=None,
                    message=f"Calibration fit failed for {analyte_name} (insufficient or degenerate standards).",
                )
            )
            continue

        if model.r_squared < min_r2:
            alerts.append(
                DiagnosticAlert(
                    code="CAL_LOW_R2",
                    severity="warning",
                    category="calibration",
                    sample_id=None,
                    analyte=analyte_name,
                    value=float(model.r_squared),
                    threshold=float(min_r2),
                    message=f"Low R² for {analyte_name}: {model.r_squared:.5f} (< {min_r2:.3f}).",
                )
            )

        for sid, nom_conc in zip(model.standard_ids, model.x_values, strict=True):
            re_val = model.pct_re.get(sid)
            if re_val is None:
                continue
            limit = max_low_std_re_pct if nom_conc == model.min_std_conc else max_cal_re_pct
            if abs(re_val) > limit:
                alerts.append(
                    DiagnosticAlert(
                        code="CAL_HIGH_PCT_RE",
                        severity="warning",
                        category="calibration",
                        sample_id=sid,
                        analyte=analyte_name,
                        value=float(re_val),
                        threshold=float(limit),
                        message=(
                            f"Calibrator '{sid}' for {analyte_name} ({nom_conc:g} ug/L) has "
                            f"%RE = {re_val:+.1f}% (limit ±{limit:.0f}%)."
                        ),
                    )
                )

    return alerts


def diagnostics_to_dataframe(alerts: List[DiagnosticAlert]) -> pd.DataFrame:
    """Converts a list of DiagnosticAlert objects into a structured summary DataFrame."""
    if not alerts:
        return pd.DataFrame(columns=DIAGNOSTIC_COLUMNS)
    rows = [
        {
            "Severity": a.severity.upper(),
            "Category": a.category,
            "Code": a.code,
            "Sample ID": a.sample_id,
            "Analyte": a.analyte,
            "Value": a.value,
            "Threshold": a.threshold,
            "Message": a.message,
        }
        for a in alerts
    ]
    return pd.DataFrame(rows, columns=DIAGNOSTIC_COLUMNS)
