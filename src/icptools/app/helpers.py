"""
Pure-Python workbench helpers for the interactive ICP-MS / ICP-OES app (zero Streamlit dependency).
Provides in-memory loaders, self-contained demo datasets, contextual action cues,
table bridges, and export dispatchers.
"""

import copy
import re
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
import pandas as pd

from ..calibration import estimate_instrumental_lod_loq
from ..models import Batch, Sample, SampleMatrix, SampleType, StandardMix
from ..multidilution import export_multidilution_bytes, select_optimal_dilution
from ..parsers.agilent import apply_calibration_table, parse_agilent_calibration, parse_agilent_counts
from ..parsers.generic import (
    _parse_generic_analyte_header,
    detect_delimiter,
    infer_generic_column_mapping,
    list_excel_sheets,
    parse_generic_counts,
    read_raw_table,
)
from ..parsers.prep import apply_sample_prep
from ..pipeline import Processor
from ..profiles.recipe import RunRecipe, SampleOverride
from ..reporting import (
    export_excel_formula_bytes,
    export_split_dilution_bytes,
    is_wash_sample,
)
from ..reporting_html import export_html_report_bytes
from ..utils import assign_internal_standards, compute_sample_loq_and_value, format_loq_value
from .demos import DemoBundle, DemoKey, build_demo_dataset

__all__ = ["DemoBundle", "DemoKey", "build_demo_dataset"]


def _resolve_sheet_name(data: bytes, filename: str, requested: Union[int, str]) -> Union[int, str]:
    sheets = list_excel_sheets(data, filename=filename)
    if not sheets:
        return 0
    if isinstance(requested, str) and requested in sheets:
        return requested
    if isinstance(requested, int) and 0 <= requested < len(sheets):
        return requested
    return 0


def load_batch_from_bytes(
    counts_bytes: bytes,
    counts_name: str,
    *,
    parser_mode: Literal["agilent", "generic"] = "agilent",
    counts_sheet: Union[int, str] = 0,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
    cal_bytes: Optional[bytes] = None,
    cal_sheet: Union[int, str] = 0,
    prep_bytes: Optional[bytes] = None,
    prep_name: Optional[str] = None,
    prep_sheet: Union[int, str] = 0,
    sample_col: Optional[str] = None,
    type_col: Optional[str] = None,
    level_col: Optional[str] = None,
    dilution_col: Optional[str] = None,
    comment_col: Optional[str] = None,
    analyte_cols: Optional[List[str]] = None,
    istd_cols: Optional[List[str]] = None,
) -> Batch:
    """Loads a Batch purely from in-memory bytes with optional CAL.xlsx and sample prep sheet."""
    resolved_counts_sheet = _resolve_sheet_name(counts_bytes, counts_name, counts_sheet)
    if parser_mode == "generic":
        batch = parse_generic_counts(
            counts_bytes,
            filename=counts_name,
            sheet_name=resolved_counts_sheet,
            header_row=header_row,
            delimiter=delimiter,
            decimal=decimal,
            sample_col=sample_col,
            type_col=type_col,
            level_col=level_col,
            dilution_col=dilution_col,
            comment_col=comment_col,
            analyte_cols=analyte_cols,
            istd_cols=istd_cols,
        )
    else:
        batch = parse_agilent_counts(
            counts_bytes,
            sheet_name=resolved_counts_sheet,
            batch_name=counts_name.rsplit(".", 1)[0] or "Agilent_Batch",
        )
        if cal_bytes is not None:
            resolved_cal_sheet = _resolve_sheet_name(cal_bytes, "CAL.xlsx", cal_sheet)
            cal_data = parse_agilent_calibration(cal_bytes, sheet_name=resolved_cal_sheet)
            apply_calibration_table(batch, cal_data)

    if prep_bytes is not None:
        p_name = prep_name or "prep.csv"
        resolved_prep_sheet = _resolve_sheet_name(prep_bytes, p_name, prep_sheet)
        apply_sample_prep(batch, prep_bytes, sheet_name=resolved_prep_sheet, filename=p_name)

    return batch


def evaluate_istd_cue(batch: Batch, is_limits: Tuple[float, float] = (70.0, 120.0)) -> Dict[str, Any]:
    """Evaluates whether internal standard recoveries remain within acceptable limits."""
    active = [s for s in batch.samples if not s.excluded and s.is_recovery]
    if not active:
        return {
            "status": "unavailable",
            "headline": "No internal standard recovery data available.",
            "details": "Map at least one internal standard (ISTD) column to monitor matrix drift/suppression.",
        }
    lo, hi = is_limits
    out_of_range = [
        (s.display_name, is_name, rec) for s in active for is_name, rec in s.is_recovery.items() if rec < lo or rec > hi
    ]
    if out_of_range:
        sample_names = ", ".join(dict.fromkeys(f"{n} ({k}: {v:.1f}%)" for n, k, v in out_of_range[:4]))
        return {
            "status": "recommended",
            "headline": f"{len(out_of_range)} ISTD reading(s) outside {lo:.0f}–{hi:.0f}% limits.",
            "details": f"Review matrix suppression or exclude washes: {sample_names}.",
        }
    all_recs = [v for s in active for v in s.is_recovery.values()]
    return {
        "status": "optional",
        "headline": f"All ISTD recoveries within {lo:.0f}–{hi:.0f}% ({min(all_recs):.1f}–{max(all_recs):.1f}%).",
        "details": f"Checked {len(active)} active sample(s).",
    }


def evaluate_calibration_cue(
    processor: Processor,
    min_r2: float = 0.995,
    max_re_pct: float = 15.0,
) -> Dict[str, Any]:
    """Summarizes calibration curve linearity (R²) and %RE across all fitted analytes."""
    models = processor.calibration_models
    if not models:
        return {
            "status": "unavailable",
            "headline": "No calibration curves fitted yet.",
            "details": "Provide a CAL.xlsx table or apply a StandardMix preset.",
        }
    issues: List[str] = []
    for name, m in models.items():
        if not m.fit_successful:
            issues.append(f"{name} (fit failed)")
        elif m.r_squared < min_r2:
            issues.append(f"{name} (R²={m.r_squared:.4f})")
        else:
            high_re = [abs(v) for v in m.pct_re.values() if v is not None and abs(v) > max_re_pct]
            if high_re:
                issues.append(f"{name} (max |%RE|={max(high_re):.1f}%)")
    if issues:
        return {
            "status": "recommended",
            "headline": f"{len(issues)} analyte curve(s) need attention.",
            "details": "Consider excluding saturated/flyer standards or switching to 1/x or 1/x^2 weighting: "
            + ", ".join(issues[:6]),
        }
    return {
        "status": "optional",
        "headline": f"All {len(models)} analyte curves pass R² ≥ {min_r2:.3f} and |%RE| ≤ {max_re_pct:.0f}%.",
        "details": "Ready for QA/QC verification and reporting.",
    }


def evaluate_overrange_cue(batch: Batch, processor: Processor) -> Dict[str, Any]:
    """Flags unknown samples exceeding the highest calibration standard."""
    unknowns = [s for s in batch.samples if not s.excluded and s.sample_type == SampleType.UNKNOWN]
    if not unknowns or not processor.calibration_models:
        return {
            "status": "unavailable",
            "headline": "No calibrated unknown samples to check.",
            "details": "",
        }
    hits: List[str] = []
    for s in unknowns:
        for a, m in processor.calibration_models.items():
            if not m.fit_successful or m.max_std_conc <= 0.0:
                continue
            c = s.instrument_concentrations.get(a)
            if c is not None and c > m.max_std_conc:
                hits.append(f"{s.display_name} ({a}: {c:.1f} > {m.max_std_conc:.1f})")
    if hits:
        return {
            "status": "recommended",
            "headline": f"{len(hits)} measurement(s) exceed calibration range.",
            "details": "Use Split/Multi-Dilution reporting or dilute and re-run: " + ", ".join(hits[:4]),
        }
    return {
        "status": "optional",
        "headline": "All unknown measurements are at or below the maximum calibration standard.",
        "details": f"Checked {len(unknowns)} active unknown sample(s).",
    }


def build_generic_column_roles_df(
    raw_df: pd.DataFrame,
    *,
    meta_cols: set[str],
    analyte_cols: Optional[List[str]] = None,
    istd_cols: Optional[List[str]] = None,
    decimal: str = ".",
) -> pd.DataFrame:
    """
    Builds a PyArrow/WASM-safe DataFrame assigning every non-metadata column a role:
    ``"Analyte"``, ``"ISTD"``, or ``"Ignore"``.
    """
    if raw_df is None or raw_df.empty:
        return pd.DataFrame(columns=["Column", "First Value", "Detected", "Role"])

    if analyte_cols is None and istd_cols is None:
        inferred = infer_generic_column_mapping(raw_df, decimal=decimal)
        active_analytes = set(inferred["analyte_cols"])
        active_istds = set(inferred["istd_cols"])
    else:
        active_analytes = set(analyte_cols or [])
        active_istds = set(istd_cols or [])

    rows: List[Dict[str, str]] = []
    for col in raw_df.columns:
        col_str = str(col)
        if col_str in meta_cols:
            continue
        non_null = raw_df[col].dropna()
        first_val = str(non_null.iloc[0])[:32] if not non_null.empty else "—"
        parsed = _parse_generic_analyte_header(col_str, allow_bare_element=True)
        if parsed is not None:
            p_name, _p_elem, _p_mass, p_is_istd, p_gas = parsed
            tag = f"{p_name} [{p_gas}]" if p_gas else p_name
            detected = f"{tag} (ISTD)" if p_is_istd else tag
        else:
            detected = "Unrecognized"

        if col_str in active_istds:
            role = "ISTD"
        elif col_str in active_analytes:
            role = "Analyte"
        else:
            role = "Ignore"

        rows.append({"Column": col_str, "First Value": first_val, "Detected": detected, "Role": role})
    return pd.DataFrame(rows)


def extract_generic_column_roles_from_df(edited_df: pd.DataFrame) -> Tuple[List[str], List[str]]:
    """Extracts ``(analyte_cols, istd_cols)`` from the Tab 0 generic column role editor."""
    analyte_cols: List[str] = []
    istd_cols: List[str] = []
    if edited_df is None or edited_df.empty:
        return analyte_cols, istd_cols
    for _, row in edited_df.iterrows():
        col_name = str(row.get("Column", "")).strip()
        if not col_name:
            continue
        role = str(row.get("Role", "Ignore")).strip()
        if role == "ISTD":
            istd_cols.append(col_name)
        elif role == "Analyte":
            analyte_cols.append(col_name)
    return analyte_cols, istd_cols


def build_samples_editor_df(batch: Batch) -> pd.DataFrame:
    """Returns a PyArrow/WASM-safe DataFrame for interactive sample metadata editing."""
    has_acq = any(s.acq_datetime for s in batch.samples)
    rows: List[Dict[str, Any]] = []
    for s in batch.samples:
        row: Dict[str, Any] = {
            "Excluded": bool(s.excluded),
            "Sample ID": str(s.sample_id),
            "Client Name": str(s.client_name or ""),
            "Type": str(s.sample_type.value),
            "Level": float(s.level) if s.level is not None else None,
            "Matrix": str(s.matrix.value),
            "Prep Group": str(s.prep_group or ""),
            "Mass (g)": float(s.mass),
            "% Humidity": float(s.percent_humidity),
            "Vol (mL)": float(s.final_volume),
            "DF": float(s.dilution_factor),
            "Parent ID": str(s.parent_sample_id or ""),
        }
        if has_acq:
            row["Acq. Date-Time"] = str(s.acq_datetime or "")
        rows.append(row)
    return pd.DataFrame(rows)


def extract_sample_overrides_from_df(
    batch: Batch,
    edited_df: pd.DataFrame,
    *,
    base_batch: Optional[Batch] = None,
    existing_overrides: Optional[List[SampleOverride]] = None,
) -> Tuple[List[str], List[SampleOverride]]:
    """
    Diffs an edited samples table back into ``(excluded_ids, sample_overrides)``.
    When ``base_batch`` is provided, emits only samples and fields that actually differ
    from the raw parsed sample metadata, while preserving any existing QC/Spike target
    dictionaries from ``existing_overrides``.
    """
    excluded_ids: List[str] = []
    overrides: List[SampleOverride] = []
    if edited_df is None or edited_df.empty:
        return excluded_ids, overrides

    existing_qc_by_sid: Dict[str, Tuple[Dict[str, float], Dict[str, float]]] = {}
    for prev in existing_overrides or []:
        if prev.expected_concentrations or prev.spike_concentrations:
            existing_qc_by_sid[prev.sample_id] = (
                dict(prev.expected_concentrations),
                dict(prev.spike_concentrations),
            )

    def _float_diff(new_v: Optional[float], old_v: Optional[float], tol: float = 1e-9) -> bool:
        if new_v is None and old_v is None:
            return False
        if new_v is None or old_v is None:
            return True
        return abs(new_v - old_v) > tol

    for _, row in edited_df.iterrows():
        sid = str(row.get("Sample ID", "")).strip()
        if not sid or batch.get_sample(sid) is None:
            continue
        is_excl = bool(row.get("Excluded", False))
        if is_excl:
            excluded_ids.append(sid)
        client_raw = str(row.get("Client Name", "") or "").strip()
        prep_raw = str(row.get("Prep Group", "") or "").strip()
        parent_raw = str(row.get("Parent ID", "") or "").strip()
        stype_raw = str(row.get("Type", "") or "").strip()
        matrix_raw = str(row.get("Matrix", "") or "").strip()

        raw_lvl = row.get("Level")
        level_val = float(raw_lvl) if raw_lvl is not None and pd.notna(raw_lvl) else None
        mass_val = float(row["Mass (g)"]) if pd.notna(row.get("Mass (g)")) and float(row["Mass (g)"]) > 0 else None
        hum_val = (
            float(row["% Humidity"])
            if pd.notna(row.get("% Humidity")) and 0.0 <= float(row["% Humidity"]) < 100.0
            else None
        )
        vol_val = float(row["Vol (mL)"]) if pd.notna(row.get("Vol (mL)")) and float(row["Vol (mL)"]) > 0 else None
        df_val = float(row["DF"]) if pd.notna(row.get("DF")) and float(row["DF"]) > 0 else None
        prev_exp, prev_spk = existing_qc_by_sid.get(sid, ({}, {}))

        if base_batch is None:
            overrides.append(
                SampleOverride(
                    sample_id=sid,
                    excluded=is_excl if is_excl else None,
                    client_name=client_raw or None,
                    sample_type=stype_raw or None,
                    level=level_val,
                    matrix=matrix_raw or None,
                    prep_group=prep_raw or None,
                    mass=mass_val,
                    percent_humidity=hum_val,
                    final_volume=vol_val,
                    dilution_factor=df_val,
                    parent_sample_id=parent_raw or None,
                    expected_concentrations=prev_exp,
                    spike_concentrations=prev_spk,
                )
            )
            continue

        base_s = base_batch.get_sample(sid)
        if base_s is None:
            continue

        ov_excl = is_excl if is_excl != bool(base_s.excluded) else None
        ov_client = (client_raw or None) if (client_raw or None) != base_s.client_name else None
        ov_type = stype_raw if (stype_raw and stype_raw != base_s.sample_type.value) else None
        ov_level = level_val if _float_diff(level_val, base_s.level) else None
        ov_matrix = matrix_raw if (matrix_raw and matrix_raw != base_s.matrix.value) else None
        ov_prep = (prep_raw or None) if (prep_raw or None) != base_s.prep_group else None
        ov_mass = mass_val if (mass_val is not None and _float_diff(mass_val, base_s.mass)) else None
        ov_hum = hum_val if (hum_val is not None and _float_diff(hum_val, base_s.percent_humidity)) else None
        ov_vol = vol_val if (vol_val is not None and _float_diff(vol_val, base_s.final_volume)) else None
        ov_df = df_val if (df_val is not None and _float_diff(df_val, base_s.dilution_factor)) else None
        ov_parent = (parent_raw or None) if (parent_raw or None) != base_s.parent_sample_id else None

        if (
            any(
                v is not None
                for v in (
                    ov_excl,
                    ov_client,
                    ov_type,
                    ov_level,
                    ov_matrix,
                    ov_prep,
                    ov_mass,
                    ov_hum,
                    ov_vol,
                    ov_df,
                    ov_parent,
                )
            )
            or prev_exp
            or prev_spk
        ):
            overrides.append(
                SampleOverride(
                    sample_id=sid,
                    excluded=ov_excl,
                    client_name=ov_client,
                    sample_type=ov_type,
                    level=ov_level,
                    matrix=ov_matrix,
                    prep_group=ov_prep,
                    mass=ov_mass,
                    percent_humidity=ov_hum,
                    final_volume=ov_vol,
                    dilution_factor=ov_df,
                    parent_sample_id=ov_parent,
                    expected_concentrations=prev_exp,
                    spike_concentrations=prev_spk,
                )
            )
    return excluded_ids, overrides


def apply_bulk_prep_to_df(
    editor_df: pd.DataFrame,
    *,
    sample_type_filter: str = "UNK",
    name_contains: str = "",
    matrix: Optional[str] = None,
    prep_group: Optional[str] = None,
    mass: Optional[float] = None,
    percent_humidity: Optional[float] = None,
    final_volume: Optional[float] = None,
    dilution_factor: Optional[float] = None,
) -> Tuple[pd.DataFrame, int]:
    """Applies bulk preparation parameters to matching rows in the samples editor DataFrame."""
    out = editor_df.copy()
    if out.empty:
        return out, 0
    needle = name_contains.strip().lower()
    updated = 0
    for idx, row in out.iterrows():
        if bool(row.get("Excluded", False)):
            continue
        stype = str(row.get("Type", "")).strip()
        if sample_type_filter != "ALL" and stype != sample_type_filter:
            continue
        if needle:
            sid_low = str(row.get("Sample ID", "")).lower()
            cname_low = str(row.get("Client Name", "")).lower()
            if needle not in sid_low and needle not in cname_low:
                continue
        if matrix is not None:
            out.at[idx, "Matrix"] = matrix
        if prep_group is not None:
            out.at[idx, "Prep Group"] = prep_group
        if mass is not None and mass > 0.0:
            out.at[idx, "Mass (g)"] = float(mass)
        if percent_humidity is not None and 0.0 <= percent_humidity < 100.0:
            out.at[idx, "% Humidity"] = float(percent_humidity)
        if final_volume is not None and final_volume > 0.0:
            out.at[idx, "Vol (mL)"] = float(final_volume)
        if dilution_factor is not None and dilution_factor > 0.0:
            out.at[idx, "DF"] = float(dilution_factor)
        updated += 1
    return out, updated


def auto_exclude_washes_in_df(batch: Batch, editor_df: pd.DataFrame) -> Tuple[pd.DataFrame, int]:
    """Marks all rows matching ``is_wash_sample`` as excluded in ``editor_df``."""
    out = editor_df.copy()
    if out.empty:
        return out, 0
    count = 0
    for idx, row in out.iterrows():
        sid = str(row.get("Sample ID", "")).strip()
        sample = batch.get_sample(sid)
        if sample is not None and is_wash_sample(sample) and not bool(row.get("Excluded", False)):
            out.at[idx, "Excluded"] = True
            count += 1
    return out, count


def merge_calibration_matrices(
    existing: Dict[str, Dict[str, float]],
    incoming: Dict[str, Dict[str, float]],
    *,
    mode: Literal["replace", "merge_overwrite", "merge_keep"] = "merge_overwrite",
) -> Dict[str, Dict[str, float]]:
    """Combines an existing calibration concentration matrix with an incoming matrix."""
    if mode == "replace":
        return {sid: {a: float(v) for a, v in cmap.items()} for sid, cmap in incoming.items() if cmap}
    merged: Dict[str, Dict[str, float]] = {
        sid: {a: float(v) for a, v in cmap.items()} for sid, cmap in existing.items() if cmap
    }
    for sid, cmap in incoming.items():
        if not cmap:
            continue
        dest = merged.setdefault(sid, {})
        for a, v in cmap.items():
            if mode == "merge_keep" and a in dest:
                continue
            dest[a] = float(v)
    return merged


def build_qc_targets_df(batch: Batch) -> pd.DataFrame:
    """Builds an editable QC/SPIKE target concentration table (ug/L) for active QC and SPIKE rows."""
    quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    qc_samples = [s for s in batch.samples if not s.excluded and s.sample_type in (SampleType.QC, SampleType.SPIKE)]
    cols = ["Sample ID", "Type", "Parent ID"] + quant_analytes
    rows: List[Dict[str, Any]] = []
    for s in qc_samples:
        row: Dict[str, Any] = {
            "Sample ID": str(s.sample_id),
            "Type": str(s.sample_type.value),
            "Parent ID": str(s.parent_sample_id or ""),
        }
        src_map = (
            s.spike_concentrations
            if s.sample_type == SampleType.SPIKE
            else (s.expected_concentrations or s.known_concentrations)
        )
        for a in quant_analytes:
            val = src_map.get(a)
            row[a] = float(val) if val is not None else None
        rows.append(row)
    return pd.DataFrame(rows, columns=cols)


def extract_qc_targets_from_df(
    batch: Batch,
    edited_df: pd.DataFrame,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    """Extracts ``(expected_by_sid, spike_by_sid)`` from the Tab 4 QC/Spike targets editor."""
    expected_by_sid: Dict[str, Dict[str, float]] = {}
    spike_by_sid: Dict[str, Dict[str, float]] = {}
    if edited_df is None or edited_df.empty or "Sample ID" not in edited_df.columns:
        return expected_by_sid, spike_by_sid
    analyte_cols = [str(c) for c in edited_df.columns if str(c) not in ("Sample ID", "Type", "Parent ID")]
    for _, row in edited_df.iterrows():
        sid = str(row.get("Sample ID", "")).strip()
        sample = batch.get_sample(sid)
        if not sid or sample is None:
            continue
        vals: Dict[str, float] = {}
        for a in analyte_cols:
            raw_v = row.get(a)
            if raw_v is None or pd.isna(raw_v) or str(raw_v).strip() == "":
                continue
            fval = float(raw_v)
            if fval > 0.0:
                vals[a] = fval
        if sample.sample_type == SampleType.SPIKE:
            spike_by_sid[sid] = vals
        else:
            expected_by_sid[sid] = vals
    return expected_by_sid, spike_by_sid


def populate_qc_targets_from_standard(
    batch: Batch,
    target_sample_ids: List[str],
    source_standard_id: str,
) -> Dict[str, Dict[str, float]]:
    """Copies known concentrations from ``source_standard_id`` into ``target_sample_ids``."""
    std = batch.get_sample(source_standard_id)
    if std is None or not std.known_concentrations:
        return {}
    quant_names = {name for name, a in batch.analytes.items() if not a.is_internal_standard}
    src_vals = {a: float(v) for a, v in std.known_concentrations.items() if a in quant_names and float(v) > 0.0}
    return {sid: dict(src_vals) for sid in target_sample_ids if batch.get_sample(sid) is not None}


def merge_qc_targets_into_overrides(
    existing_overrides: List[SampleOverride],
    expected_by_sid: Dict[str, Dict[str, float]],
    spike_by_sid: Dict[str, Dict[str, float]],
) -> List[SampleOverride]:
    """Merges QC expected and matrix-spike target dicts into ``existing_overrides`` without losing prep edits."""
    by_sid: Dict[str, SampleOverride] = {ov.sample_id: copy.deepcopy(ov) for ov in existing_overrides}
    all_touched = set(expected_by_sid.keys()) | set(spike_by_sid.keys())
    for sid in sorted(all_touched):
        ov = by_sid.get(sid)
        if ov is None:
            ov = SampleOverride(sample_id=sid)
            by_sid[sid] = ov
        if sid in expected_by_sid:
            ov.expected_concentrations = {a: float(v) for a, v in expected_by_sid[sid].items()}
        if sid in spike_by_sid:
            ov.spike_concentrations = {a: float(v) for a, v in spike_by_sid[sid].items()}
    return list(by_sid.values())


def get_multiline_elements(batch: Batch) -> Dict[str, List[str]]:
    """Returns ``{element: [analyte_names...]}`` for elements with ≥ 2 quantitative isotopes/wavelengths."""
    by_elem: Dict[str, List[str]] = {}
    for name, a in batch.analytes.items():
        if a.is_internal_standard:
            continue
        by_elem.setdefault(a.element, []).append(name)
    return {elem: lines for elem, lines in by_elem.items() if len(lines) >= 2}


def build_line_comparison_df(
    batch: Batch,
    processor: Processor,
    *,
    max_diff_pct: float = 15.0,
) -> pd.DataFrame:
    """Compares calibrated concentrations across multiple isotopes/wavelengths per element to spot interferences."""
    del processor
    multiline = get_multiline_elements(batch)
    cols = [
        "Element",
        "Sample",
        "Lines",
        "Min Conc (ug/L)",
        "Max Conc (ug/L)",
        "Max %Diff",
        "Status",
        "Line Values (ug/L)",
    ]
    if not multiline:
        return pd.DataFrame(columns=cols)

    unknowns = [s for s in batch.samples if not s.excluded and s.sample_type == SampleType.UNKNOWN]
    rows: List[Dict[str, Any]] = []
    for elem, lines in multiline.items():
        for s in unknowns:
            vals = [
                (line, float(s.instrument_concentrations[line]))
                for line in lines
                if line in s.instrument_concentrations and not np.isnan(s.instrument_concentrations[line])
            ]
            pos_vals = [(line, v) for line, v in vals if v > 0.0]
            if len(pos_vals) < 2:
                continue
            nums = [v for _, v in pos_vals]
            c_min = min(nums)
            c_max = max(nums)
            mean_c = (c_min + c_max) / 2.0
            pct_diff = ((c_max - c_min) / mean_c) * 100.0 if mean_c > 0.0 else 0.0
            rows.append(
                {
                    "Element": elem,
                    "Sample": s.display_name,
                    "Lines": ", ".join(lines),
                    "Min Conc (ug/L)": round(c_min, 3),
                    "Max Conc (ug/L)": round(c_max, 3),
                    "Max %Diff": round(pct_diff, 1),
                    "Status": "INTERFERENCE?" if pct_diff > max_diff_pct else "OK",
                    "Line Values (ug/L)": " | ".join(f"{ln}: {v:.2f}" for ln, v in pos_vals),
                }
            )
    return pd.DataFrame(rows, columns=cols)


def apply_preferred_lines(batch: Batch, preferred_by_element: Dict[str, str]) -> List[str]:
    """Returns ordered quantitative analytes keeping all single-line elements plus chosen preferred lines."""
    selected: List[str] = []
    for name, a in batch.analytes.items():
        if a.is_internal_standard:
            continue
        pref = preferred_by_element.get(a.element)
        if pref is None or pref == name:
            selected.append(name)
    return selected


def resolve_scoped_sample_ids(
    batch: Batch,
    prep_groups: Optional[List[str]] = None,
) -> Optional[List[str]]:
    """Returns active non-calibration sample IDs matching ``prep_groups``, or ``None`` when unscoped."""
    if not prep_groups:
        return None
    wanted = {pg.strip() for pg in prep_groups if pg.strip()}
    if not wanted:
        return None
    return [
        s.sample_id
        for s in batch.samples
        if not s.excluded
        and s.sample_type not in (SampleType.BLANK, SampleType.STANDARD)
        and (s.prep_group or "").strip() in wanted
    ]


def get_calibration_standards(batch: Batch) -> List[Sample]:
    """Returns non-excluded ``BLANK``/``STANDARD`` samples ordered by ``(level, sequence_index)``."""
    indexed = [
        (idx, s)
        for idx, s in enumerate(batch.samples)
        if not s.excluded and s.sample_type in (SampleType.BLANK, SampleType.STANDARD)
    ]
    indexed.sort(key=lambda pair: (float(pair[1].level) if pair[1].level is not None else float("inf"), pair[0]))
    return [s for _, s in indexed]


def extract_calibration_concentrations_from_batch(batch: Batch) -> Dict[str, Dict[str, float]]:
    """Captures quantitative ``known_concentrations`` from active ``BLANK``/``STANDARD`` samples."""
    quant_names = {a_name for a_name, a in batch.analytes.items() if not a.is_internal_standard}
    out: Dict[str, Dict[str, float]] = {}
    for s in get_calibration_standards(batch):
        cmap = {k: float(v) for k, v in s.known_concentrations.items() if (k in quant_names or not quant_names)}
        if cmap:
            out[str(s.sample_id)] = cmap
    return out


def build_calibration_matrix_df(batch: Batch) -> pd.DataFrame:
    """Builds an editable Analyte × Standard calibration matrix (values in ug/L; blank = NaN)."""
    quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    stds = get_calibration_standards(batch)
    rows: List[Dict[str, Any]] = []
    for analyte_name in quant_analytes:
        row: Dict[str, Any] = {"Analyte": str(analyte_name)}
        for s in stds:
            val = s.known_concentrations.get(analyte_name)
            row[str(s.sample_id)] = float(val) if val is not None else None
        rows.append(row)
    cols = ["Analyte"] + [str(s.sample_id) for s in stds]
    return pd.DataFrame(rows, columns=cols)


def extract_calibration_matrix_from_df(
    batch: Batch,
    edited_df: pd.DataFrame,
) -> Dict[str, Dict[str, float]]:
    """Converts an edited Analyte × Standard DataFrame into ``{sample_id: {analyte: conc_ug_L}}``."""
    result: Dict[str, Dict[str, float]] = {}
    if edited_df is None or edited_df.empty or "Analyte" not in edited_df.columns:
        return result
    std_cols = [c for c in edited_df.columns if str(c) != "Analyte"]
    for col in std_cols:
        sid = str(col)
        if batch.get_sample(sid) is None:
            continue
        conc_map: Dict[str, float] = {}
        for _, row in edited_df.iterrows():
            analyte_name = str(row.get("Analyte", "")).strip()
            if not analyte_name:
                continue
            raw_val = row.get(col)
            if raw_val is None or pd.isna(raw_val) or str(raw_val).strip() == "":
                continue
            fval = float(raw_val)
            if fval < 0.0:
                raise ValueError(f"Calibration concentration for '{analyte_name}' in '{sid}' must be >= 0.0.")
            conc_map[analyte_name] = fval
        if conc_map:
            result[sid] = conc_map
    return result


def build_analyte_method_df(
    batch: Batch,
    default_weighting: str,
    instrument_loqs: Dict[str, float],
) -> pd.DataFrame:
    """Builds a bulk editable analyte method table (ISTD, weighting override, and LoQ)."""
    del default_weighting
    rows: List[Dict[str, Any]] = []
    for name, a in batch.analytes.items():
        if a.is_internal_standard:
            continue
        rows.append(
            {
                "Analyte": str(name),
                "Element": str(a.element),
                "Gas Mode": str(a.gas_mode or "—"),
                "Assigned ISTD": str(batch.analyte_to_is.get(name, "(None)")),
                "Weighting": str(batch.analyte_weightings.get(name, "(default)")),
                "LoQ (ug/L)": float(instrument_loqs.get(name, 0.1)),
            }
        )
    return pd.DataFrame(rows)


def extract_analyte_method_from_df(
    edited_df: pd.DataFrame,
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, float]]:
    """Extracts ``(analyte_to_is, analyte_weightings, instrument_loqs)`` from the bulk method table."""
    analyte_to_is: Dict[str, str] = {}
    analyte_weightings: Dict[str, str] = {}
    instrument_loqs: Dict[str, float] = {}
    if edited_df is None or edited_df.empty:
        return analyte_to_is, analyte_weightings, instrument_loqs

    for _, row in edited_df.iterrows():
        analyte = str(row.get("Analyte", "")).strip()
        if not analyte:
            continue
        istd = str(row.get("Assigned ISTD", "(None)") or "(None)").strip()
        if not istd or istd == "(None)":
            analyte_to_is[analyte] = ""
        else:
            analyte_to_is[analyte] = istd
        wt = str(row.get("Weighting", "(default)") or "(default)").strip()
        if wt and wt != "(default)":
            analyte_weightings[analyte] = wt
        raw_loq = row.get("LoQ (ug/L)")
        if raw_loq is not None and pd.notna(raw_loq):
            instrument_loqs[analyte] = max(0.0, float(raw_loq))
    return analyte_to_is, analyte_weightings, instrument_loqs


def _lookup_stock_concentration(stock: Dict[str, float], element: str, analyte_name: str) -> Optional[float]:
    if analyte_name in stock:
        return float(stock[analyte_name])
    if element in stock:
        return float(stock[element])
    lower_map = {k.strip().lower(): float(v) for k, v in stock.items()}
    if analyte_name.strip().lower() in lower_map:
        return lower_map[analyte_name.strip().lower()]
    if element.strip().lower() in lower_map:
        return lower_map[element.strip().lower()]
    return None


def build_standard_mix_matrix(
    batch: Batch,
    mix: StandardMix,
    levels: Dict[str, float],
    *,
    mode: Literal["nominal", "dilution"] = "nominal",
    reference_element: Optional[str] = None,
) -> Dict[str, Dict[str, float]]:
    """
    Computes a full ``{sample_id: {analyte_name: conc_ug_L}}`` matrix from a ``StandardMix``.

    - ``mode="nominal"``: ``conc = nominal * (stock[elem] / stock[ref_elem])`` (ug/L), ``0.0`` when ``nominal <= 0``.
    - ``mode="dilution"``: ``conc = (stock[elem] * 1000.0) / df`` (stock mg/L -> ug/L), ``0.0`` when ``df <= 0``.
    """
    ref_elem = reference_element or mix.reference_element
    ref_stock = 1.0
    if mode == "nominal" and ref_elem:
        found_ref = _lookup_stock_concentration(mix.stock_concentrations, ref_elem, ref_elem)
        if found_ref is not None and found_ref > 0.0:
            ref_stock = found_ref

    quant_analytes = [(name, a) for name, a in batch.analytes.items() if not a.is_internal_standard]
    matrix: Dict[str, Dict[str, float]] = {}

    for ident, raw_val in levels.items():
        val = float(raw_val)
        sample = batch.get_sample(str(ident))
        if sample is None:
            try:
                lvl_num = float(ident)
                sample = next((s for s in batch.samples if s.level == lvl_num), None)
            except ValueError:
                pass
        if sample is None:
            continue

        conc_map: Dict[str, float] = {}
        for analyte_name, analyte in quant_analytes:
            stock_val = _lookup_stock_concentration(mix.stock_concentrations, analyte.element, analyte_name)
            if stock_val is None:
                continue
            if val <= 0.0:
                conc_map[analyte_name] = 0.0
            elif mode == "dilution":
                conc_map[analyte_name] = float((stock_val * 1000.0) / val)
            else:
                conc_map[analyte_name] = float(val * (stock_val / ref_stock))
        if conc_map:
            matrix[str(sample.sample_id)] = conc_map
    return matrix


def _match_header_to_standard_id(header: str, stds: List[Sample]) -> Optional[str]:
    clean = header.strip()
    if not clean:
        return None
    low = clean.lower()
    for s in stds:
        if s.sample_id.strip().lower() == low or (s.sample_name and s.sample_name.strip().lower() == low):
            return str(s.sample_id)
    # Try matching "Level N", "L N", "S N", or numeric headers against sample.level
    m_lvl = re.match(r"^(?:level|lvl|l|s|std)?\s*(\d+(?:\.\d+)?)$", low)
    if m_lvl:
        num = float(m_lvl.group(1))
        for s in stds:
            if s.level is not None and float(s.level) == num:
                return str(s.sample_id)
        for s in stds:
            if s.sample_name and s.sample_name.strip().lower() == f"s{int(num)}":
                return str(s.sample_id)
    return None


def _parse_wide_matrix_table(batch: Batch, df: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    if df is None or df.empty or len(df.columns) < 2:
        return {}
    analyte_col: Optional[str] = None
    for col in df.columns:
        if str(col).strip().lower() in ("analyte", "element", "name", "isotope"):
            analyte_col = str(col)
            break
    if analyte_col is None:
        analyte_col = str(df.columns[0])

    stds = get_calibration_standards(batch)
    quant_by_lower: Dict[str, str] = {}
    elem_to_quant: Dict[str, List[str]] = {}
    for a_name, a in batch.analytes.items():
        if a.is_internal_standard:
            continue
        quant_by_lower[a_name.strip().lower()] = a_name
        elem_to_quant.setdefault(a.element.strip().lower(), []).append(a_name)

    col_to_sid: Dict[Any, str] = {}
    for col in df.columns:
        if str(col) == analyte_col:
            continue
        matched_sid = _match_header_to_standard_id(str(col), stds)
        if matched_sid is not None:
            col_to_sid[col] = matched_sid

    if not col_to_sid:
        return {}

    result: Dict[str, Dict[str, float]] = {}
    for _, row in df.iterrows():
        raw_an = str(row.get(analyte_col, "") or "").strip()
        if not raw_an:
            continue
        low_an = raw_an.lower()
        targets: List[str] = []
        if low_an in quant_by_lower:
            targets = [quant_by_lower[low_an]]
        elif low_an in elem_to_quant:
            targets = elem_to_quant[low_an]
        if not targets:
            continue
        for col, sid in col_to_sid.items():
            raw_val = row.get(col)
            if raw_val is None or pd.isna(raw_val) or str(raw_val).strip() == "":
                continue
            try:
                fval = float(raw_val)
            except (TypeError, ValueError):
                continue
            if fval < 0.0:
                continue
            cmap = result.setdefault(sid, {})
            for t in targets:
                cmap[t] = fval
    return result


def parse_calibration_file_to_matrix(
    batch: Batch,
    data: bytes,
    filename: str,
    *,
    sheet_name: Union[int, str] = 0,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, str]]:
    """
    Parses an uploaded calibration table (Agilent ``CAL.xlsx`` or wide CSV/Excel matrix)
    into ``(calibration_concentrations, analyte_to_is)`` without mutating ``batch``.
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("xlsx", "xls"):
        resolved_sheet = _resolve_sheet_name(data, filename, sheet_name)
        batch_copy = copy.deepcopy(batch)
        quant_names = {a_name for a_name, a in batch_copy.analytes.items() if not a.is_internal_standard}
        for s in batch_copy.samples:
            if s.sample_type in (SampleType.BLANK, SampleType.STANDARD):
                for q in list(s.known_concentrations.keys()):
                    if q in quant_names:
                        del s.known_concentrations[q]
        try:
            cal_data = parse_agilent_calibration(data, sheet_name=resolved_sheet)
            apply_calibration_table(batch_copy, cal_data)
            extracted = extract_calibration_concentrations_from_batch(batch_copy)
            if extracted:
                istd_updates = {
                    a: is_name
                    for a, is_name in batch_copy.analyte_to_is.items()
                    if a in batch.analytes and is_name in batch.analytes
                }
                return extracted, istd_updates
        except Exception:
            pass
        wide_df = read_raw_table(data, filename=filename, sheet_name=resolved_sheet, header_row=0)
        return _parse_wide_matrix_table(batch, wide_df), {}

    delim = detect_delimiter(data)
    wide_df = read_raw_table(data, filename=filename, header_row=0, delimiter=delim)
    return _parse_wide_matrix_table(batch, wide_df), {}


def build_calibration_points_df(batch: Batch, processor: Processor, analyte: str) -> pd.DataFrame:
    """Returns a table of all calibration standards for ``analyte`` including excluded points."""
    model = processor.calibration_models.get(analyte)
    excluded_pts = set(batch.excluded_cal_points.get(analyte, []))
    std_ids = batch.analyte_calibration_standards.get(analyte)

    rows: List[Dict[str, Any]] = []
    for s in batch.samples:
        if s.excluded or analyte not in s.known_concentrations:
            continue
        if std_ids is not None:
            is_match = (
                s.sample_id in std_ids
                or (s.sample_name is not None and s.sample_name in std_ids)
                or (s.data_file is not None and s.data_file in std_ids)
            )
            if not is_match:
                continue
        elif s.sample_type not in (SampleType.STANDARD, SampleType.BLANK):
            continue

        nom = float(s.known_concentrations[analyte])
        ratio = float(s.is_corrected_intensities.get(analyte, 0.0))
        included = s.sample_id not in excluded_pts
        back_calc = (
            float(model.calculate_concentration(ratio))
            if (model is not None and model.fit_successful and included)
            else None
        )
        pct_re = float(((back_calc - nom) / nom) * 100.0) if (back_calc is not None and nom > 0.0) else None
        rows.append(
            {
                "Include": bool(included),
                "Standard ID": str(s.sample_id),
                "Nominal (ug/L)": nom,
                "IS Ratio": ratio,
                "Back-Calc (ug/L)": back_calc,
                "%RE": pct_re,
            }
        )
    return pd.DataFrame(rows)


def build_client_preview_df(
    batch: Batch,
    processor: Processor,
    *,
    instrument_loqs: Optional[Dict[str, float]] = None,
    unit: Optional[str] = None,
    analytes: Optional[List[str]] = None,
    prep_groups: Optional[List[str]] = None,
    report_mode: Literal["standard", "split_dilution", "multidilution"] = "standard",
    high_analytes: Optional[List[str]] = None,
    low_analytes: Optional[List[str]] = None,
    high_units: str = "mg/L",
    low_units: str = "ug/L",
    exclude_washes: bool = True,
) -> pd.DataFrame:
    """Builds a formatted client preview DataFrame with dynamic `< LoQ` qualification."""
    loq_dict = instrument_loqs or {}
    wanted_groups = {pg.strip() for pg in (prep_groups or []) if pg.strip()}
    unknowns = [
        s
        for s in batch.samples
        if not s.excluded
        and s.sample_type == SampleType.UNKNOWN
        and (not exclude_washes or not is_wash_sample(s))
        and (not wanted_groups or (s.prep_group or "").strip() in wanted_groups)
    ]
    if not unknowns:
        return pd.DataFrame()

    def _fmt_cell(s: Any, a: str, target_unit: str) -> str:
        inst_loq = float(loq_dict.get(a, 0.1))
        val, s_loq, dec = compute_sample_loq_and_value(s, a, inst_loq, target_unit)
        return format_loq_value(val, s_loq, dec)

    if report_mode == "split_dilution":
        h_list = list(high_analytes or [])
        l_list = list(low_analytes or [])
        high_map = {s.display_name: s for s in unknowns if s.dilution_factor > 1.0}
        low_map = {s.display_name: s for s in unknowns if s.dilution_factor <= 1.0}
        names = list(dict.fromkeys([s.display_name for s in unknowns]))
        out_rows: List[Dict[str, str]] = []
        for name in names:
            row: Dict[str, str] = {"Sample": name}
            sh = high_map.get(name)
            sl = low_map.get(name)
            for a in h_list:
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({high_units})"] = _fmt_cell(sh, a, high_units) if sh is not None else "—"
            for a in l_list:
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({low_units})"] = _fmt_cell(sl, a, low_units) if sl is not None else "—"
            out_rows.append(row)
        return pd.DataFrame(out_rows)

    target_analytes = (
        [a for a in analytes if a in batch.analytes]
        if analytes
        else [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    )
    if report_mode == "multidilution":
        has_solid = any(s.matrix == SampleMatrix.SOLID for s in unknowns)
        has_film = any(s.matrix == SampleMatrix.FILM for s in unknowns)
        u_str = unit or ("mg/kg" if has_solid else ("ug" if has_film else "ug/L"))
        by_name: Dict[str, List[Any]] = {}
        for s in unknowns:
            by_name.setdefault(s.display_name, []).append(s)
        out_rows = []
        for name, group in by_name.items():
            row = {"Sample": name}
            for a in target_analytes:
                m = processor.calibration_models.get(a)
                max_std = m.max_std_conc if (m is not None and m.fit_successful) else None
                best = select_optimal_dilution(group, analyte=a, max_standard_conc=max_std, loq=loq_dict.get(a, 0.1))
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({u_str})"] = f"{_fmt_cell(best, a, u_str)} [{best.dilution_factor:g}x]"
            out_rows.append(row)
        return pd.DataFrame(out_rows)

    has_solid = any(s.matrix == SampleMatrix.SOLID for s in unknowns)
    has_film = any(s.matrix == SampleMatrix.FILM for s in unknowns)
    u_str = unit or ("mg/kg" if has_solid else ("ug" if has_film else "ug/L"))
    out_rows = []
    for s in unknowns:
        row = {"Sample": s.display_name, "Matrix": s.matrix.value, "DF": f"{s.dilution_factor:g}"}
        for a in target_analytes:
            elem = batch.analytes[a].element if a in batch.analytes else a
            row[f"{elem} ({u_str})"] = _fmt_cell(s, a, u_str)
        out_rows.append(row)
    return pd.DataFrame(out_rows)


def auto_assign_best_istds(batch: Batch) -> Dict[str, str]:
    """
    Assigns the best available internal standard for every quantitative analyte in ``batch``
    without mutating ``batch.analyte_to_is``.
    """
    return assign_internal_standards(batch, overwrite=True, mutate=False)


def suggest_loqs_from_blanks(batch: Batch, processor: Processor) -> Dict[str, float]:
    """Suggests blank-based instrumental LoQs (10 * s_blk / slope) rounded to 3 significant figures."""
    suggested: Dict[str, float] = {}
    for analyte_name in processor.calibration_models:
        _, loq = estimate_instrumental_lod_loq(batch, processor, analyte_name)
        if loq is not None and loq > 0.0:
            suggested[analyte_name] = float(f"{loq:.3g}")
    return suggested


def suggest_loqs_from_lowest_std(batch: Batch) -> Dict[str, float]:
    """Sets instrumental LoQ for each analyte to its lowest positive active calibration standard (ug/L)."""
    suggested: Dict[str, float] = {}
    for a_name, a in batch.analytes.items():
        if a.is_internal_standard:
            continue
        excluded_pts = set(batch.excluded_cal_points.get(a_name, []))
        pos_vals: List[float] = []
        for s in batch.samples:
            if s.excluded or s.sample_type != SampleType.STANDARD:
                continue
            if s.sample_id in excluded_pts or (s.sample_name is not None and s.sample_name in excluded_pts):
                continue
            val = s.known_concentrations.get(a_name)
            if val is not None and float(val) > 0.0:
                pos_vals.append(float(val))
        if pos_vals:
            suggested[a_name] = min(pos_vals)
    return suggested


def export_workbook_bytes(batch: Batch, recipe: RunRecipe) -> Tuple[str, bytes]:
    """Dispatches Excel formula report generation according to ``recipe.report_mode``."""
    base = (recipe.batch_name or batch.name or "icptools_report").replace(" ", "_")
    loqs = recipe.instrument_loqs or None
    scoped_samples = resolve_scoped_sample_ids(batch, recipe.prep_groups)
    if recipe.report_mode == "split_dilution":
        high_s: Optional[List[str]] = None
        low_s: Optional[List[str]] = None
        if scoped_samples is not None:
            high_s = [
                sid
                for sid in scoped_samples
                if (s := batch.get_sample(sid)) is not None
                and s.sample_type == SampleType.UNKNOWN
                and s.dilution_factor > 1.0
                and (not recipe.exclude_washes or not is_wash_sample(s))
            ]
            low_s = [
                sid
                for sid in scoped_samples
                if (s := batch.get_sample(sid)) is not None
                and s.sample_type == SampleType.UNKNOWN
                and s.dilution_factor <= 1.0
                and (not recipe.exclude_washes or not is_wash_sample(s))
            ]
        payload = export_split_dilution_bytes(
            batch=batch,
            high_analytes=recipe.high_analytes,
            low_analytes=recipe.low_analytes,
            high_samples=high_s,
            low_samples=low_s,
            instrument_loqs=loqs,
            high_units=recipe.high_units,
            low_units=recipe.low_units,
            weighting=recipe.default_weighting,
            report_title=recipe.report_title or None,
            exclude_washes=recipe.exclude_washes,
            include_qc_sheet=recipe.include_qc_sheet,
            qc_limits=recipe.qc_limits,
        )
        return f"{base}_split_dilution.xlsx", payload
    if recipe.report_mode == "multidilution":
        payload = export_multidilution_bytes(
            batch=batch,
            instrument_loqs=loqs,
            unit=recipe.unit,
            analytes=recipe.analytes or None,
            samples=scoped_samples,
            weighting=recipe.default_weighting,
            report_title=recipe.report_title or None,
            include_qc_sheet=recipe.include_qc_sheet,
            qc_limits=recipe.qc_limits,
        )
        return f"{base}_multidilution.xlsx", payload
    payload = export_excel_formula_bytes(
        batch=batch,
        instrument_loqs=loqs,
        analytes=recipe.analytes or None,
        samples=scoped_samples,
        unit=recipe.unit,
        weighting=recipe.default_weighting,
        report_title=recipe.report_title or None,
        include_qc_sheet=recipe.include_qc_sheet,
        qc_limits=recipe.qc_limits,
    )
    return f"{base}_formula_report.xlsx", payload


def export_html_bytes(
    batch: Batch,
    processor: Processor,
    recipe: RunRecipe,
    *,
    lab_name: str = "ICP-MS / ICP-OES Laboratory",
    offline: bool = False,
) -> Tuple[str, bytes]:
    """Exports the companion interactive HTML report to ``(filename, bytes)``."""
    base = (recipe.batch_name or batch.name or "icptools_report").replace(" ", "_")
    scoped_samples = resolve_scoped_sample_ids(batch, recipe.prep_groups)
    payload = export_html_report_bytes(
        batch=batch,
        processor=processor,
        report_title=recipe.report_title or None,
        lab_name=lab_name,
        instrument_loqs=recipe.instrument_loqs or None,
        unit=recipe.unit,
        analytes=recipe.analytes or None,
        samples=scoped_samples,
        is_limits=recipe.qc_limits.is_recovery,
        qc_limits=recipe.qc_limits,
        notes=recipe.notes or None,
        offline=offline,
    )
    return f"{base}_report.html", payload


def export_script_text(
    recipe: RunRecipe,
    *,
    counts_name: str,
    cal_name: Optional[str],
    prep_name: Optional[str],
    output_name: str,
) -> str:
    """Generates a standalone co-locatable ``process_run.py`` script."""
    return recipe.generate_python_script(
        counts_filename=counts_name,
        cal_filename=cal_name,
        prep_filename=prep_name,
        output_filename=output_name,
    )
