"""Shared Streamlit session-state management, caching, and navigation helpers for the workbench."""

import copy
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import pandas as pd
import streamlit as st

from ..diagnostics import DiagnosticAlert, run_diagnostics
from ..parsers.generic import list_excel_sheets, read_raw_table
from ..profiles.profile import LabProfile, QCLimits
from ..profiles.recipe import RunRecipe
from ..qc import get_qc_summary
from .demos import DemoBundle, DemoKey, build_demo_dataset
from .guidance import build_starter_generic_csv_bytes, build_starter_prep_csv_bytes
from .helpers import export_html_bytes, export_workbook_bytes, load_batch_from_bytes

TAB_LABELS: List[str] = [
    ":material/tune: 0. Import",
    ":material/checklist: 1. Samples & prep",
    ":material/grid_on: 2. Calibration setup",
    ":material/straighten: 3. Curves & fit",
    ":material/verified: 4. QA/QC & diagnostics",
    ":material/table_view: 5. Results & dilutions",
    ":material/download: 6. Export & profile",
]


@st.cache_data(show_spinner=False)
def cached_starter_prep() -> bytes:
    return build_starter_prep_csv_bytes()


@st.cache_data(show_spinner=False)
def cached_starter_generic() -> bytes:
    return build_starter_generic_csv_bytes()


@st.cache_data(max_entries=8, show_spinner=False)
def cached_demo(demo_key: DemoKey) -> DemoBundle:
    return build_demo_dataset(demo_key)


@st.cache_data(max_entries=16, show_spinner=False)
def cached_excel_sheets(data: bytes, filename: str) -> List[str]:
    return list_excel_sheets(data, filename=filename)


@st.cache_data(max_entries=16, show_spinner=False)
def cached_raw_preview(
    data: bytes,
    filename: str,
    sheet_name: Union[int, str],
    header_row: int,
    delimiter: Optional[str],
    decimal: str,
) -> pd.DataFrame:
    return read_raw_table(
        data,
        filename=filename,
        sheet_name=sheet_name,
        header_row=header_row,
        delimiter=delimiter,
        decimal=decimal,
    )


@st.cache_data(max_entries=16, show_spinner=False)
def cached_export_excel(cache_key: str, _batch: Any, _recipe: RunRecipe) -> Tuple[str, bytes]:
    del cache_key
    return export_workbook_bytes(_batch, _recipe)


@st.cache_data(max_entries=16, show_spinner=False)
def cached_export_html(
    cache_key: str,
    _batch: Any,
    _proc: Any,
    _recipe: RunRecipe,
    lab_name: str,
    offline: bool,
) -> Tuple[str, bytes]:
    del cache_key
    return export_html_bytes(_batch, _proc, _recipe, lab_name=lab_name, offline=offline)


@st.cache_data(max_entries=8, show_spinner=False)
def cached_base_batch(
    base_key: str,
    _counts_bytes: bytes,
    counts_name: str,
    parser_mode: Literal["agilent", "generic"],
    counts_sheet: Union[int, str],
    header_row: int,
    delimiter: Optional[str],
    decimal: str,
    _cal_bytes: Optional[bytes],
    cal_sheet: Union[int, str],
    _prep_bytes: Optional[bytes],
    prep_name: Optional[str],
    sample_col: Optional[str],
    type_col: Optional[str],
    level_col: Optional[str],
    dilution_col: Optional[str],
    comment_col: Optional[str],
    analyte_cols: Optional[Tuple[str, ...]],
    istd_cols: Optional[Tuple[str, ...]],
) -> Any:
    del base_key
    return load_batch_from_bytes(
        _counts_bytes,
        counts_name,
        parser_mode=parser_mode,
        counts_sheet=counts_sheet,
        header_row=header_row,
        delimiter=delimiter,
        decimal=decimal,
        cal_bytes=_cal_bytes,
        cal_sheet=cal_sheet,
        prep_bytes=_prep_bytes,
        prep_name=prep_name,
        sample_col=sample_col,
        type_col=type_col,
        level_col=level_col,
        dilution_col=dilution_col,
        comment_col=comment_col,
        analyte_cols=list(analyte_cols) if analyte_cols is not None else None,
        istd_cols=list(istd_cols) if istd_cols is not None else None,
    )


@st.cache_data(max_entries=8, show_spinner=False)
def cached_processed_run(
    run_key: str,
    _base_batch: Any,
    _recipe: RunRecipe,
    _active_profile: Optional[LabProfile],
    has_cal_bytes: bool,
    has_manual_cal: bool,
) -> Tuple[Any, Any, List[DiagnosticAlert], pd.DataFrame, Dict[str, str]]:
    del run_key
    batch = copy.deepcopy(_base_batch)
    custom_mixes = _active_profile.standard_mixes if _active_profile is not None else None
    profile_cal_matches: Dict[str, str] = {}
    if _active_profile is not None:
        _active_profile.apply_istd_preferences(batch)
        for a_name, wt in _active_profile.analyte_weightings.items():
            if a_name in batch.analytes and a_name not in _recipe.analyte_weightings:
                batch.analyte_weightings[a_name] = wt
        if (
            not has_manual_cal
            and not has_cal_bytes
            and (_active_profile.calibration_table or _active_profile.calibration_mix_name)
        ):
            profile_cal_matches = _active_profile.apply_calibration_table(batch, overwrite=False)
    proc = _recipe.apply_to_batch(batch, process=True, custom_mixes=custom_mixes)
    qc_limits = _recipe.qc_limits
    alerts = run_diagnostics(
        batch,
        proc,
        is_limits=qc_limits.is_recovery,
        max_rsd_pct=qc_limits.max_rsd_pct,
        min_r2=qc_limits.min_r2,
        max_cal_re_pct=qc_limits.max_cal_re_pct,
        max_low_std_re_pct=qc_limits.max_low_std_re_pct,
        instrument_loqs=_recipe.instrument_loqs or None,
    )
    qc_df = get_qc_summary(
        batch,
        is_limits=qc_limits.is_recovery,
        ccv_limits=qc_limits.ccv,
        crm_limits=qc_limits.crm,
        spike_limits=qc_limits.spike,
        dup_rpd_max=qc_limits.dup_rpd_max,
    )
    return batch, proc, alerts, qc_df, profile_cal_matches


def df_has_unsaved_changes(original: pd.DataFrame, edited: pd.DataFrame) -> bool:
    """Returns True when an edited DataFrame differs from the baseline rendered DataFrame."""
    if original.shape != edited.shape or list(original.columns) != list(edited.columns):
        return True
    for col in original.columns:
        s_orig = original[col].reset_index(drop=True)
        s_edit = edited[col].reset_index(drop=True)
        for v1, v2 in zip(s_orig.tolist(), s_edit.tolist(), strict=True):
            n1 = pd.isna(v1)
            n2 = pd.isna(v2)
            if n1 and n2:
                continue
            if n1 != n2:
                return True
            if isinstance(v1, bool) or isinstance(v2, bool):
                if bool(v1) != bool(v2):
                    return True
            elif isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
                if abs(float(v1) - float(v2)) > 1e-9:
                    return True
            elif str(v1).strip() != str(v2).strip():
                return True
    return False


def init_defaults() -> None:
    if "counts_bytes" not in st.session_state:
        st.session_state["counts_bytes"] = None
        st.session_state["counts_name"] = ""
        st.session_state["cal_bytes"] = None
        st.session_state["cal_name"] = None
        st.session_state["prep_bytes"] = None
        st.session_state["prep_name"] = None
        st.session_state["parser_mode"] = "agilent"
        st.session_state["counts_sheet"] = 0
        st.session_state["cal_sheet"] = 0
        st.session_state["header_row"] = 0
        st.session_state["delimiter"] = None
        st.session_state["decimal"] = "."
        st.session_state["sample_col"] = None
        st.session_state["type_col"] = None
        st.session_state["level_col"] = None
        st.session_state["dilution_col"] = None
        st.session_state["comment_col"] = None
        st.session_state["analyte_cols"] = []
        st.session_state["istd_cols"] = []
        st.session_state["col_map_custom"] = False
        st.session_state["col_map_nonce"] = 0
        st.session_state["default_weighting"] = "blank_offset"
        st.session_state["analyte_weightings"] = {}
        st.session_state["analyte_to_is"] = {}
        st.session_state["excluded_samples"] = []
        st.session_state["excluded_cal_points"] = {}
        st.session_state["sample_overrides"] = []
        st.session_state["standard_mix_name"] = None
        st.session_state["standard_mix_mode"] = "nominal"
        st.session_state["standard_mix_levels"] = {}
        st.session_state["calibration_concentrations"] = {}
        st.session_state["samples_editor_nonce"] = 0
        st.session_state["cal_editor_nonce"] = 0
        st.session_state["method_editor_nonce"] = 0
        st.session_state["loq_editor_nonce"] = 0
        st.session_state["qc_targets_nonce"] = 0
        st.session_state["instrument_loqs"] = {}
        st.session_state["report_mode"] = "standard"
        st.session_state["unit"] = None
        st.session_state["report_analytes"] = []
        st.session_state["report_prep_groups"] = []
        st.session_state["high_analytes"] = []
        st.session_state["low_analytes"] = []
        st.session_state["high_units"] = "mg/L"
        st.session_state["low_units"] = "ug/L"
        st.session_state["exclude_washes"] = True
        st.session_state["include_qc_sheet"] = True
        st.session_state["report_title"] = ""
        st.session_state["notes"] = ""
        st.session_state["qc_limits"] = QCLimits()
        st.session_state["lab_name"] = "ICP-MS / ICP-OES Laboratory"
        st.session_state["lab_short_name"] = ""
        st.session_state["active_profile"] = None
        st.session_state["_loaded_profile_sig"] = None
        st.session_state["uploader_nonce"] = 0


def apply_recipe_to_state(recipe: RunRecipe) -> None:
    st.session_state["parser_mode"] = recipe.parser_mode
    st.session_state["counts_sheet"] = recipe.counts_sheet
    st.session_state["cal_sheet"] = recipe.cal_sheet
    st.session_state["header_row"] = int(recipe.header_row)
    st.session_state["delimiter"] = recipe.delimiter
    st.session_state["decimal"] = recipe.decimal
    st.session_state["sample_col"] = recipe.sample_col
    st.session_state["type_col"] = recipe.type_col
    st.session_state["level_col"] = recipe.level_col
    st.session_state["dilution_col"] = recipe.dilution_col
    st.session_state["comment_col"] = recipe.comment_col
    st.session_state["analyte_cols"] = list(recipe.analyte_cols)
    st.session_state["istd_cols"] = list(recipe.istd_cols)
    st.session_state["col_map_custom"] = bool(recipe.analyte_cols or recipe.istd_cols)
    st.session_state["col_map_nonce"] = int(st.session_state.get("col_map_nonce", 0)) + 1
    st.session_state["default_weighting"] = recipe.default_weighting
    st.session_state["analyte_weightings"] = dict(recipe.analyte_weightings)
    st.session_state["analyte_to_is"] = dict(recipe.analyte_to_is)
    st.session_state["excluded_samples"] = list(recipe.excluded_samples)
    st.session_state["excluded_cal_points"] = {k: list(v) for k, v in recipe.excluded_cal_points.items()}
    st.session_state["sample_overrides"] = list(recipe.sample_overrides)
    st.session_state["standard_mix_name"] = recipe.standard_mix_name
    st.session_state["standard_mix_mode"] = "nominal"
    st.session_state["standard_mix_levels"] = dict(recipe.standard_mix_levels)
    st.session_state["calibration_concentrations"] = {k: dict(v) for k, v in recipe.calibration_concentrations.items()}
    st.session_state["samples_editor_nonce"] = int(st.session_state.get("samples_editor_nonce", 0)) + 1
    st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
    st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
    st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
    st.session_state["qc_targets_nonce"] = int(st.session_state.get("qc_targets_nonce", 0)) + 1
    st.session_state["instrument_loqs"] = dict(recipe.instrument_loqs)
    st.session_state["report_mode"] = recipe.report_mode
    st.session_state["unit"] = recipe.unit
    st.session_state["report_analytes"] = list(recipe.analytes)
    st.session_state["report_prep_groups"] = list(recipe.prep_groups)
    st.session_state.pop("tab5_report_analytes", None)
    st.session_state.pop("tab5_report_prep_groups", None)
    st.session_state["high_analytes"] = list(recipe.high_analytes)
    st.session_state["low_analytes"] = list(recipe.low_analytes)
    st.session_state["high_units"] = recipe.high_units
    st.session_state["low_units"] = recipe.low_units
    st.session_state["exclude_washes"] = bool(recipe.exclude_washes)
    st.session_state["include_qc_sheet"] = bool(recipe.include_qc_sheet)
    st.session_state["report_title"] = recipe.report_title
    st.session_state["notes"] = recipe.notes
    st.session_state["qc_limits"] = recipe.qc_limits


def clear_file_specific_overrides() -> None:
    st.session_state["sample_col"] = None
    st.session_state["type_col"] = None
    st.session_state["level_col"] = None
    st.session_state["dilution_col"] = None
    st.session_state["comment_col"] = None
    st.session_state["analyte_cols"] = []
    st.session_state["istd_cols"] = []
    st.session_state["col_map_custom"] = False
    st.session_state["standard_mix_name"] = None
    st.session_state["standard_mix_mode"] = "nominal"
    st.session_state["standard_mix_levels"] = {}
    st.session_state["calibration_concentrations"] = {}
    st.session_state["analyte_to_is"] = {}
    st.session_state["analyte_weightings"] = {}
    st.session_state["excluded_samples"] = []
    st.session_state["excluded_cal_points"] = {}
    st.session_state["sample_overrides"] = []
    st.session_state["report_analytes"] = []
    st.session_state["report_prep_groups"] = []
    st.session_state.pop("tab5_report_analytes", None)
    st.session_state.pop("tab5_report_prep_groups", None)
    st.session_state["col_map_nonce"] = int(st.session_state.get("col_map_nonce", 0)) + 1
    st.session_state["samples_editor_nonce"] = int(st.session_state.get("samples_editor_nonce", 0)) + 1
    st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
    st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
    st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
    st.session_state["qc_targets_nonce"] = int(st.session_state.get("qc_targets_nonce", 0)) + 1


def build_current_recipe(
    batch_name: str,
    *,
    effective_cal_concs: Optional[Dict[str, Dict[str, float]]] = None,
) -> RunRecipe:
    cal_concs = (
        {k: dict(v) for k, v in st.session_state["calibration_concentrations"].items()}
        if st.session_state["calibration_concentrations"]
        else ({k: dict(v) for k, v in effective_cal_concs.items()} if effective_cal_concs else {})
    )
    return RunRecipe(
        batch_name=batch_name,
        parser_mode=st.session_state["parser_mode"],
        counts_sheet=st.session_state["counts_sheet"],
        cal_sheet=st.session_state["cal_sheet"],
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=str(st.session_state["decimal"]),
        sample_col=st.session_state["sample_col"],
        type_col=st.session_state["type_col"],
        level_col=st.session_state["level_col"],
        dilution_col=st.session_state["dilution_col"],
        comment_col=st.session_state["comment_col"],
        analyte_cols=list(st.session_state["analyte_cols"]) if st.session_state["col_map_custom"] else [],
        istd_cols=list(st.session_state["istd_cols"]) if st.session_state["col_map_custom"] else [],
        report_title=str(st.session_state["report_title"]),
        notes=str(st.session_state["notes"]),
        excluded_samples=list(st.session_state["excluded_samples"]),
        excluded_cal_points={k: list(v) for k, v in st.session_state["excluded_cal_points"].items()},
        default_weighting=str(st.session_state["default_weighting"]),
        analyte_weightings=dict(st.session_state["analyte_weightings"]),
        analyte_to_is=dict(st.session_state["analyte_to_is"]),
        standard_mix_name=st.session_state["standard_mix_name"],
        standard_mix_levels=dict(st.session_state["standard_mix_levels"]),
        calibration_concentrations=cal_concs,
        instrument_loqs=dict(st.session_state["instrument_loqs"]),
        report_mode=st.session_state["report_mode"],
        unit=st.session_state["unit"],
        analytes=list(st.session_state["report_analytes"]),
        prep_groups=list(st.session_state["report_prep_groups"]),
        high_analytes=list(st.session_state["high_analytes"]),
        low_analytes=list(st.session_state["low_analytes"]),
        high_units=str(st.session_state["high_units"]),
        low_units=str(st.session_state["low_units"]),
        exclude_washes=bool(st.session_state["exclude_washes"]),
        include_qc_sheet=bool(st.session_state["include_qc_sheet"]),
        qc_limits=st.session_state["qc_limits"],
        sample_overrides=list(st.session_state["sample_overrides"]),
    )


def render_cue(cue: Dict[str, Any]) -> None:
    msg = f"**{cue['headline']}**"
    if cue.get("details"):
        msg += f"  \n{cue['details']}"
    status = str(cue.get("status", "unavailable"))
    if status == "recommended":
        st.warning(msg)
    elif status == "optional":
        st.success(msg)
    else:
        st.info(msg)


def render_step_nav(current_idx: int) -> None:
    st.space("small")
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            if current_idx > 0:
                prev_label = TAB_LABELS[current_idx - 1].split(" ", 1)[1]
                if st.button(
                    f"Previous: {prev_label}",
                    key=f"nav_prev_{current_idx}",
                    icon=":material/arrow_back:",
                ):
                    st.session_state["_pending_tab"] = TAB_LABELS[current_idx - 1]
                    st.rerun()
            st.caption(f"Step {current_idx + 1} of {len(TAB_LABELS)}")
            if current_idx < len(TAB_LABELS) - 1:
                next_label = TAB_LABELS[current_idx + 1].split(" ", 1)[1]
                if st.button(
                    f"Next: {next_label}",
                    key=f"nav_next_{current_idx}",
                    type="primary",
                    icon=":material/arrow_forward:",
                ):
                    st.session_state["_pending_tab"] = TAB_LABELS[current_idx + 1]
                    st.rerun()
