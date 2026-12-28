"""
Interactive ICP-MS / ICP-OES Analyst Workbench built on icptools + Streamlit.
Runs both locally (`icptools-app`) and 100% client-side in stlite WebAssembly.
"""

import copy
import hashlib
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import pandas as pd
import streamlit as st

from icptools.app.guidance import (
    AUTHOR_EMAIL,
    AUTHOR_NAME,
    DEMO_CARDS_META,
    EXPECTED_FILES_GUIDE,
    FIELD_HELP,
    GITHUB_ISSUES_URL,
    GITHUB_PROFILE_URL,
    GITHUB_REPO_URL,
    GLOSSARY_ENTRIES,
    REPORT_MODE_DESCRIPTIONS,
    WEIGHTING_DESCRIPTIONS,
    WORKFLOW_STEPS,
    build_export_readiness_summary,
    build_starter_generic_csv_bytes,
    build_starter_prep_csv_bytes,
)
from icptools.app.helpers import (
    DemoBundle,
    DemoKey,
    apply_bulk_prep_to_df,
    apply_preferred_lines,
    auto_assign_best_istds,
    auto_exclude_washes_in_df,
    build_analyte_method_df,
    build_calibration_matrix_df,
    build_calibration_points_df,
    build_client_preview_df,
    build_demo_dataset,
    build_generic_column_roles_df,
    build_line_comparison_df,
    build_qc_targets_df,
    build_samples_editor_df,
    build_standard_mix_matrix,
    evaluate_calibration_cue,
    evaluate_istd_cue,
    evaluate_overrange_cue,
    export_html_bytes,
    export_script_text,
    export_workbook_bytes,
    extract_analyte_method_from_df,
    extract_calibration_concentrations_from_batch,
    extract_calibration_matrix_from_df,
    extract_generic_column_roles_from_df,
    extract_qc_targets_from_df,
    extract_sample_overrides_from_df,
    get_calibration_standards,
    get_multiline_elements,
    load_batch_from_bytes,
    merge_calibration_matrices,
    merge_qc_targets_into_overrides,
    parse_calibration_file_to_matrix,
    populate_qc_targets_from_standard,
    suggest_loqs_from_blanks,
    suggest_loqs_from_lowest_std,
)
from icptools.calibration import VALID_WEIGHTINGS
from icptools.diagnostics import DiagnosticAlert, diagnostics_to_dataframe, run_diagnostics
from icptools.models import SampleMatrix, SampleType, StandardMix
from icptools.parsers.generic import (
    detect_delimiter,
    detect_header_row,
    infer_generic_column_mapping,
    list_excel_sheets,
    read_raw_table,
)
from icptools.profiles.profile import LabProfile, QCLimits
from icptools.profiles.recipe import RunRecipe, SampleOverride
from icptools.profiles.standards_mixes import BUILTIN_STANDARD_MIXES
from icptools.qc import get_qc_summary
from icptools.reporting import get_calibration_summary
from icptools.reporting_html import (
    build_calibration_figure,
    build_istd_stability_figure,
    build_line_comparison_figure,
    build_qc_summary_figure,
)

TAB_LABELS: List[str] = [
    ":material/tune: 0. Import",
    ":material/checklist: 1. Samples & prep",
    ":material/grid_on: 2. Calibration setup",
    ":material/straighten: 3. Curves & fit",
    ":material/verified: 4. QA/QC & diagnostics",
    ":material/table_view: 5. Results & dilutions",
    ":material/download: 6. Export & profile",
]

st.set_page_config(
    page_title="icptools — Interactive ICP-MS / ICP-OES Workbench",
    page_icon=":material/science:",
    layout="wide",
    menu_items={
        "Get Help": f"{GITHUB_REPO_URL}#readme",
        "Report a bug": GITHUB_ISSUES_URL,
        "About": (
            f"**icptools Workbench** — Created by **{AUTHOR_NAME}** "
            f"([{AUTHOR_EMAIL}](mailto:{AUTHOR_EMAIL}) · [GitHub]({GITHUB_REPO_URL})).\n\n"
            "ISO/IEC 17025 ICP-MS & ICP-OES batch processing with live native Excel formula "
            "reports, QA/QC evaluation, and reproducible TOML recipes."
        ),
    },
)


@st.cache_data(show_spinner=False)
def _cached_starter_prep() -> bytes:
    return build_starter_prep_csv_bytes()


@st.cache_data(show_spinner=False)
def _cached_starter_generic() -> bytes:
    return build_starter_generic_csv_bytes()


@st.cache_data(max_entries=8, show_spinner=False)
def _cached_demo(demo_key: DemoKey) -> DemoBundle:
    return build_demo_dataset(demo_key)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_excel_sheets(data: bytes, filename: str) -> List[str]:
    return list_excel_sheets(data, filename=filename)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_raw_preview(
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
def _cached_export_excel(cache_key: str, _batch: Any, _recipe: RunRecipe) -> Tuple[str, bytes]:
    del cache_key
    return export_workbook_bytes(_batch, _recipe)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_export_html(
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
def _cached_base_batch(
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
def _cached_processed_run(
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


def _df_has_unsaved_changes(original: pd.DataFrame, edited: pd.DataFrame) -> bool:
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


def _init_defaults() -> None:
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


def _apply_recipe_to_state(recipe: RunRecipe) -> None:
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


def _load_demo(demo_key: DemoKey) -> None:
    bundle = _cached_demo(demo_key)
    st.session_state["counts_bytes"] = bundle.counts_bytes
    st.session_state["counts_name"] = bundle.counts_name
    st.session_state["cal_bytes"] = bundle.cal_bytes
    st.session_state["cal_name"] = bundle.cal_name
    st.session_state["prep_bytes"] = bundle.prep_bytes
    st.session_state["prep_name"] = bundle.prep_name
    _apply_recipe_to_state(bundle.recipe)
    st.session_state["_pending_tab"] = TAB_LABELS[0]
    st.session_state["_pending_toast"] = f"Loaded demo: {bundle.title}"
    st.rerun()


def _reset_home() -> None:
    st.session_state["counts_bytes"] = None
    st.session_state["counts_name"] = ""
    st.session_state["cal_bytes"] = None
    st.session_state["cal_name"] = None
    st.session_state["prep_bytes"] = None
    st.session_state["prep_name"] = None
    st.session_state["active_profile"] = None
    st.session_state["_loaded_profile_sig"] = None
    st.session_state["lab_short_name"] = ""
    st.session_state["uploader_nonce"] = int(st.session_state.get("uploader_nonce", 0)) + 1
    st.session_state.pop("active_tab", None)
    st.session_state.pop("_pending_tab", None)
    _apply_recipe_to_state(RunRecipe())
    st.session_state["_pending_toast"] = "Returned to workbench home."
    st.rerun()


def _render_cue(cue: Dict[str, Any]) -> None:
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


def _render_step_nav(current_idx: int) -> None:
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


def _clear_file_specific_overrides() -> None:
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


def _build_current_recipe(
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


def _render_context_bar(
    batch: Any,
    proc: Any,
    qc_df: pd.DataFrame,
    n_alerts: int,
    active_profile: Optional[LabProfile],
) -> None:
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(str(st.session_state["counts_name"]), icon=":material/description:", color="gray")
            st.badge(
                "Agilent MassHunter" if st.session_state["parser_mode"] == "agilent" else "Generic CSV/Excel",
                icon=":material/biotech:",
                color="gray",
            )
            if batch is not None:
                tot = len(batch.samples)
                act = sum(1 for s in batch.samples if not s.excluded)
                n_an = sum(1 for a in batch.analytes.values() if not a.is_internal_standard)
                st.badge(f"{act}/{tot} active", icon=":material/fact_check:", color="blue")
                st.badge(f"{n_an} analytes", icon=":material/science:", color="gray")
            st.badge(f"Weighting: {st.session_state['default_weighting']}", icon=":material/show_chart:", color="gray")
            if not qc_df.empty and "Status" in qc_df.columns:
                n_fail = int((qc_df["Status"] != "PASS").sum())
                st.badge(
                    "QA/QC PASS" if n_fail == 0 else f"{n_fail} QC fail(s)",
                    icon=":material/verified:" if n_fail == 0 else ":material/error:",
                    color="green" if n_fail == 0 else "red",
                )
            st.badge(
                "0 alerts" if n_alerts == 0 else f"{n_alerts} alert(s)",
                icon=":material/check_circle:" if n_alerts == 0 else ":material/warning:",
                color="green" if n_alerts == 0 else "orange",
            )
            if proc is not None and proc.calibration_models:
                st.badge(f"Mode: {st.session_state['report_mode']}", icon=":material/table_view:", color="blue")
            if active_profile is not None:
                st.badge(f"Profile: {active_profile.name}", icon=":material/badge:", color="blue")


def _render_sidebar() -> None:
    nonce = int(st.session_state["uploader_nonce"])
    with st.sidebar:
        st.header("Run Data")
        if st.session_state["counts_bytes"] is not None:
            if st.button(
                "Close batch / Home",
                key="sidebar_reset_home",
                icon=":material/home:",
                help=FIELD_HELP["reset_home"],
                width="stretch",
            ):
                _reset_home()

        up_counts = st.file_uploader(
            "Counts file (.xlsx, .xls, .csv, .tsv)",
            type=["xlsx", "xls", "csv", "tsv", "txt"],
            key=f"sb_counts_{nonce}",
            help=FIELD_HELP["counts_upload"],
        )
        if up_counts is not None:
            raw = up_counts.getvalue()
            if raw != st.session_state["counts_bytes"] or up_counts.name != st.session_state["counts_name"]:
                _clear_file_specific_overrides()
                st.session_state["counts_bytes"] = raw
                st.session_state["counts_name"] = up_counts.name
                is_csv = up_counts.name.lower().endswith((".csv", ".tsv", ".txt"))
                st.session_state["parser_mode"] = "generic" if is_csv else "agilent"
                if is_csv:
                    delim = detect_delimiter(raw)
                    st.session_state["delimiter"] = delim
                    st.session_state["header_row"] = detect_header_row(raw, up_counts.name, delimiter=delim)
                st.session_state["_pending_toast"] = f"Loaded counts: {up_counts.name}"

        up_cal = st.file_uploader(
            "Optional CAL.xlsx (Agilent)",
            type=["xlsx", "xls"],
            key=f"sb_cal_{nonce}",
            help=FIELD_HELP["cal_upload"],
        )
        if up_cal is not None:
            st.session_state["cal_bytes"] = up_cal.getvalue()
            st.session_state["cal_name"] = up_cal.name

        up_prep = st.file_uploader(
            "Optional sample prep (.xlsx / .csv)",
            type=["xlsx", "xls", "csv", "tsv"],
            key=f"sb_prep_{nonce}",
            help=FIELD_HELP["prep_upload"],
        )
        if up_prep is not None:
            raw_prep = up_prep.getvalue()
            if raw_prep != st.session_state["prep_bytes"] or up_prep.name != st.session_state["prep_name"]:
                st.session_state["prep_bytes"] = raw_prep
                st.session_state["prep_name"] = up_prep.name
                st.session_state["samples_editor_nonce"] = int(st.session_state.get("samples_editor_nonce", 0)) + 1

        st.space("small")
        with st.expander("Built-in ICP-MS demos", expanded=False, icon=":material/science:"):
            if st.button("Water (Split Dilution)", width="stretch", help=FIELD_HELP["demo_water"]):
                _load_demo("water_split_dilution")
            if st.button("Digested Soils (mg/kg)", width="stretch", help=FIELD_HELP["demo_soil"]):
                _load_demo("soil_digestion")
            if st.button("Generic CSV + Certipur VI", width="stretch", help=FIELD_HELP["demo_mixed"]):
                _load_demo("mixed_standard_mix")

        with st.expander("LabProfile & recipe (.toml)", expanded=False, icon=":material/folder_open:"):
            up_profile = st.file_uploader(
                "Load LabProfile.toml",
                type=["toml"],
                key=f"sb_prof_{nonce}",
                help=FIELD_HELP["lab_profile_upload"],
            )
            if up_profile is not None:
                raw_prof = up_profile.getvalue()
                prof_sig = f"{up_profile.name}:{len(raw_prof)}:{hashlib.sha256(raw_prof).hexdigest()}"
                if prof_sig != st.session_state.get("_loaded_profile_sig"):
                    try:
                        prof = LabProfile.from_toml_text(raw_prof.decode("utf-8"), source_name=up_profile.name)
                        st.session_state["_loaded_profile_sig"] = prof_sig
                        st.session_state["active_profile"] = prof
                        st.session_state["lab_name"] = prof.name
                        st.session_state["lab_short_name"] = prof.short_name or ""
                        st.session_state["default_weighting"] = prof.default_weighting
                        st.session_state["qc_limits"] = prof.qc_limits
                        if prof.analyte_weightings:
                            st.session_state["analyte_weightings"] = dict(prof.analyte_weightings)
                        if prof.default_loqs:
                            st.session_state["instrument_loqs"] = dict(prof.default_loqs)
                        if prof.high_analytes or prof.low_analytes:
                            st.session_state["high_analytes"] = list(prof.high_analytes)
                            st.session_state["low_analytes"] = list(prof.low_analytes)
                            st.session_state["high_units"] = prof.high_units
                            st.session_state["low_units"] = prof.low_units
                        st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
                        st.session_state["method_editor_nonce"] = (
                            int(st.session_state.get("method_editor_nonce", 0)) + 1
                        )
                        st.success(f"Loaded profile: {prof.name}")
                    except Exception as exc:
                        st.error(f"Invalid LabProfile TOML: {exc}")
                elif st.session_state.get("active_profile") is not None:
                    st.caption(f"Active profile: **{st.session_state['active_profile'].name}**")

            up_recipe = st.file_uploader(
                "Restore RunRecipe.toml",
                type=["toml"],
                key=f"sb_rec_{nonce}",
                help=FIELD_HELP["recipe_upload"],
            )
            if up_recipe is not None and st.button("Apply recipe", icon=":material/upload:", width="stretch"):
                try:
                    rec = RunRecipe.from_toml_text(up_recipe.getvalue().decode("utf-8"), source_name=up_recipe.name)
                    _apply_recipe_to_state(rec)
                    st.session_state["_pending_toast"] = f"Applied recipe: {up_recipe.name}"
                    st.rerun()
                except Exception as exc:
                    st.error(f"Invalid RunRecipe TOML: {exc}")

        st.divider()
        st.caption(
            f"Built by [{AUTHOR_NAME}]({GITHUB_PROFILE_URL}) · "
            f"[GitHub]({GITHUB_REPO_URL}) · "
            f"[Issues]({GITHUB_ISSUES_URL}) · "
            f"[{AUTHOR_EMAIL}](mailto:{AUTHOR_EMAIL})"
        )


def _render_landing_page() -> None:
    nonce = int(st.session_state["uploader_nonce"])
    with st.container(border=True):
        st.subheader("Zero-code ICP-MS & ICP-OES reduction workbench", anchor=False)
        st.markdown(
            "Turn raw Agilent MassHunter or generic CSV/Excel exports into **live native Excel formula workbooks**, "
            "ISO/IEC 17025 QA/QC audits, interactive HTML dashboards, and reproducible TOML recipes — 100% locally."
        )
        with st.container(horizontal=True):
            st.badge("Live Excel Formulas (SLOPE / WLS / LoQ)", icon=":material/table_view:", color="blue")
            st.badge("1/x · 1/x² · blank_offset · OLS", icon=":material/show_chart:", color="gray")
            st.badge("Split & Auto-Ranging Dilutions", icon=":material/layers:", color="gray")
            st.badge("100% Local · Data Never Leaves Device", icon=":material/lock:", color="green")

        st.space("small")
        landing_up = st.file_uploader(
            "Drop your counts file here (.xlsx, .xls, .csv, .tsv)",
            type=["xlsx", "xls", "csv", "tsv", "txt"],
            key=f"landing_counts_{nonce}",
            help=FIELD_HELP["counts_upload"],
        )
        if landing_up is not None:
            raw = landing_up.getvalue()
            _clear_file_specific_overrides()
            st.session_state["counts_bytes"] = raw
            st.session_state["counts_name"] = landing_up.name
            is_csv = landing_up.name.lower().endswith((".csv", ".tsv", ".txt"))
            st.session_state["parser_mode"] = "generic" if is_csv else "agilent"
            if is_csv:
                delim = detect_delimiter(raw)
                st.session_state["delimiter"] = delim
                st.session_state["header_row"] = detect_header_row(raw, landing_up.name, delimiter=delim)
            st.session_state["_pending_toast"] = f"Loaded counts: {landing_up.name}"
            st.rerun()

    st.space("small")
    st.subheader("How the workbench flows", anchor=False)
    for row_steps in (WORKFLOW_STEPS[:4], WORKFLOW_STEPS[4:]):
        cols = st.columns(len(row_steps), gap="small")
        for col, step in zip(cols, row_steps, strict=True):
            with col:
                with st.container(border=True, height="stretch"):
                    st.markdown(f"**{step['icon']} {step['title']}**")
                    st.caption(step["summary"])

    st.space("small")
    st.subheader("Or explore a built-in ICP-MS dataset", anchor=False)
    demo_keys: List[DemoKey] = ["water_split_dilution", "soil_digestion", "mixed_standard_mix"]
    d_cols = st.columns(3, gap="medium")
    for col, dk in zip(d_cols, demo_keys, strict=True):
        meta = DEMO_CARDS_META[dk]
        with col:
            with st.container(border=True, height="stretch"):
                st.markdown(f"#### {meta['icon']} {meta['title']}")
                with st.container(horizontal=True):
                    for lbl, clr in meta["badges"]:
                        st.badge(lbl, color=clr)
                st.caption(meta["summary"])
                st.space("stretch")
                if st.button(
                    meta["button_label"],
                    key=meta["button_key"],
                    type="primary",
                    icon=":material/play_arrow:",
                    width="stretch",
                    help=FIELD_HELP[meta["help_key"]],
                ):
                    _load_demo(dk)

    st.space("small")
    with st.expander("Expected files & starter CSV templates", expanded=False, icon=":material/table_chart:"):
        st.dataframe(pd.DataFrame(EXPECTED_FILES_GUIDE), width="stretch", hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download sample prep CSV template",
            data=_cached_starter_prep(),
            file_name="icptools_sample_prep_template.csv",
            mime="text/csv",
            icon=":material/download:",
        )
        c2.download_button(
            "Download generic ICP-MS CSV template",
            data=_cached_starter_generic(),
            file_name="icptools_generic_counts_template.csv",
            mime="text/csv",
            icon=":material/download:",
        )

    with st.expander("Built-in StandardMix catalog", expanded=False, icon=":material/library_books:"):
        mix_rows: List[Dict[str, Any]] = []
        for key, mix in BUILTIN_STANDARD_MIXES.items():
            mix_rows.append(
                {
                    "Preset": key,
                    "Reference Element": mix.reference_element or "—",
                    "N Elements": len(mix.stock_concentrations),
                    "Stock Summary (mg/L)": ", ".join(
                        f"{e}: {v:g}" for e, v in sorted(mix.stock_concentrations.items())[:10]
                    )
                    + ("…" if len(mix.stock_concentrations) > 10 else ""),
                }
            )
        st.dataframe(pd.DataFrame(mix_rows), width="stretch", hide_index=True)


def main() -> None:
    _init_defaults()

    pending_tab = st.session_state.pop("_pending_tab", None)
    if pending_tab in TAB_LABELS:
        st.session_state["active_tab"] = pending_tab

    pending_toast = st.session_state.pop("_pending_toast", None)
    if pending_toast:
        st.toast(str(pending_toast))

    with st.container(horizontal=True, vertical_alignment="center"):
        st.title("icptools ICP-MS / ICP-OES Workbench", anchor=False)
        st.badge("ISO/IEC 17025 · Live Excel Formulas", icon=":material/verified:", color="blue")
        with st.popover("Guide & glossary", icon=":material/help:"):
            for entry in GLOSSARY_ENTRIES:
                st.markdown(f"**{entry['term']}** — {entry['definition']}")
    st.caption("Zero-code elemental quantification, live Excel formula auditing, and QA/QC — 100% local in Python.")

    _render_sidebar()

    if st.session_state["counts_bytes"] is None:
        _render_landing_page()
        st.stop()

    active_profile: Optional[LabProfile] = st.session_state["active_profile"]

    base_batch = None
    batch = None
    proc = None
    alerts: List[DiagnosticAlert] = []
    qc_df = pd.DataFrame()
    load_error: Optional[str] = None
    profile_cal_matches: Dict[str, str] = {}
    qc_limits: QCLimits = st.session_state["qc_limits"]
    try:
        counts_bytes: bytes = st.session_state["counts_bytes"]
        cal_bytes: Optional[bytes] = st.session_state["cal_bytes"]
        prep_bytes: Optional[bytes] = st.session_state["prep_bytes"]
        use_custom_roles = bool(
            st.session_state["col_map_custom"] or st.session_state["analyte_cols"] or st.session_state["istd_cols"]
        )
        an_cols_arg = tuple(st.session_state["analyte_cols"]) if use_custom_roles else None
        is_cols_arg = tuple(st.session_state["istd_cols"]) if use_custom_roles else None

        base_hasher = hashlib.sha256()
        base_hasher.update(counts_bytes)
        base_hasher.update(cal_bytes or b"")
        base_hasher.update(prep_bytes or b"")
        base_meta = repr(
            (
                st.session_state["counts_name"],
                st.session_state["parser_mode"],
                st.session_state["counts_sheet"],
                int(st.session_state["header_row"]),
                st.session_state["delimiter"],
                str(st.session_state["decimal"]),
                st.session_state["cal_sheet"],
                st.session_state["prep_name"],
                st.session_state["sample_col"],
                st.session_state["type_col"],
                st.session_state["level_col"],
                st.session_state["dilution_col"],
                st.session_state["comment_col"],
                an_cols_arg,
                is_cols_arg,
            )
        )
        base_hasher.update(base_meta.encode("utf-8"))
        base_key = base_hasher.hexdigest()[:20]

        base_batch = _cached_base_batch(
            base_key,
            counts_bytes,
            str(st.session_state["counts_name"]),
            st.session_state["parser_mode"],
            st.session_state["counts_sheet"],
            int(st.session_state["header_row"]),
            st.session_state["delimiter"],
            str(st.session_state["decimal"]),
            cal_bytes,
            st.session_state["cal_sheet"],
            prep_bytes,
            st.session_state["prep_name"],
            st.session_state["sample_col"],
            st.session_state["type_col"],
            st.session_state["level_col"],
            st.session_state["dilution_col"],
            st.session_state["comment_col"],
            an_cols_arg,
            is_cols_arg,
        )
        recipe_preview = _build_current_recipe(base_batch.name)
        has_manual_cal = bool(st.session_state["calibration_concentrations"])
        prof_sig = str(st.session_state.get("_loaded_profile_sig") or "")
        run_key = hashlib.sha256(
            f"{base_key}|{prof_sig}|{cal_bytes is not None}|{has_manual_cal}|{recipe_preview.to_toml()}".encode("utf-8")
        ).hexdigest()[:20]

        batch, proc, alerts, qc_df, profile_cal_matches = _cached_processed_run(
            run_key,
            base_batch,
            recipe_preview,
            active_profile,
            cal_bytes is not None,
            has_manual_cal,
        )
    except Exception as exc:
        load_error = str(exc)

    _render_context_bar(batch, proc, qc_df, len(alerts), active_profile)

    tabs = st.tabs(TAB_LABELS, key="active_tab", on_change="rerun")
    tab_import, tab_samples, tab_cal_setup, tab_curves, tab_qc, tab_results, tab_export = tabs

    # === TAB 0: METHOD & IMPORT ===
    if tab_import.open:
        with tab_import:
            if load_error:
                st.error(f"Load / processing error: {load_error}")
            elif batch is not None:
                n_an = sum(1 for a in batch.analytes.values() if not a.is_internal_standard)
                n_is = sum(1 for a in batch.analytes.values() if a.is_internal_standard)
                st.success(
                    f"Loaded **{len(batch.samples)}** sample(s), **{n_an}** analyte(s), and **{n_is}** ISTD(s).",
                    icon=":material/check_circle:",
                )

            with st.container(border=True):
                st.subheader("A. Parser & worksheet layout")
                c1, c2, c3 = st.columns(3)
                mode_opts: List[Literal["agilent", "generic"]] = ["agilent", "generic"]
                cur_mode = st.session_state["parser_mode"]
                sel_mode = c1.selectbox(
                    "Parser mode",
                    options=mode_opts,
                    index=mode_opts.index(cur_mode) if cur_mode in mode_opts else 0,
                    format_func=lambda m: "Agilent MassHunter Excel" if m == "agilent" else "Generic CSV / Excel",
                    help=FIELD_HELP["parser_mode"],
                )
                if sel_mode is not None and sel_mode != st.session_state["parser_mode"]:
                    st.session_state["parser_mode"] = sel_mode
                    st.rerun()

                sheets = _cached_excel_sheets(st.session_state["counts_bytes"], st.session_state["counts_name"])
                if sheets:
                    cur_sh = st.session_state["counts_sheet"]
                    sh_idx = sheets.index(cur_sh) if isinstance(cur_sh, str) and cur_sh in sheets else 0
                    picked_sh = c2.selectbox("Counts worksheet", options=sheets, index=sh_idx)
                    if picked_sh is not None and picked_sh != st.session_state["counts_sheet"]:
                        st.session_state["counts_sheet"] = picked_sh
                        st.rerun()
                else:
                    hdr_val = c2.number_input(
                        "Header row (0-based)",
                        min_value=0,
                        max_value=50,
                        value=int(st.session_state["header_row"]),
                        help=FIELD_HELP["header_row"],
                    )
                    if int(hdr_val) != int(st.session_state["header_row"]):
                        st.session_state["header_row"] = int(hdr_val)
                        st.rerun()

                lab_in = c3.text_input("Laboratory name", value=str(st.session_state["lab_name"]))
                if lab_in != st.session_state["lab_name"]:
                    st.session_state["lab_name"] = lab_in

                if st.session_state["parser_mode"] == "generic":
                    if sheets:
                        hdr_val_xl = st.number_input(
                            "Header row (0-based)",
                            min_value=0,
                            max_value=50,
                            value=int(st.session_state["header_row"]),
                            key="tab0_hdr_row_xl",
                            help=FIELD_HELP["header_row"],
                        )
                        if int(hdr_val_xl) != int(st.session_state["header_row"]):
                            st.session_state["header_row"] = int(hdr_val_xl)
                            st.rerun()
                    else:
                        gc1, gc2 = st.columns(2)
                        delim_opts: List[str] = [",", ";", "\t"]
                        cur_d = st.session_state["delimiter"] or ","
                        sel_d = gc1.selectbox(
                            "Delimiter",
                            options=delim_opts,
                            index=delim_opts.index(cur_d) if cur_d in delim_opts else 0,
                            format_func=lambda d: {",": "Comma (,)", ";": "Semicolon (;)", "\t": "Tab (\\t)"}[d],
                        )
                        sel_dec = gc2.selectbox(
                            "Decimal separator",
                            options=[".", ","],
                            index=0 if st.session_state["decimal"] == "." else 1,
                        )
                        if (
                            sel_d is not None
                            and sel_dec is not None
                            and (sel_d != st.session_state["delimiter"] or sel_dec != st.session_state["decimal"])
                        ):
                            st.session_state["delimiter"] = sel_d
                            st.session_state["decimal"] = sel_dec
                            st.rerun()

            if st.session_state["parser_mode"] == "generic":
                raw_for_map: Optional[pd.DataFrame] = None
                try:
                    raw_for_map = _cached_raw_preview(
                        st.session_state["counts_bytes"],
                        st.session_state["counts_name"],
                        st.session_state["counts_sheet"],
                        int(st.session_state["header_row"]),
                        st.session_state["delimiter"],
                        str(st.session_state["decimal"]),
                    )
                except Exception as exc:
                    st.warning(f"Cannot read columns for mapping: {exc}")

                if raw_for_map is not None and not raw_for_map.empty:
                    with st.container(border=True):
                        st.subheader("B. Column mapping & analyte / ISTD roles")
                        st.caption(FIELD_HELP["generic_column_mapping"])
                        all_cols = [str(c) for c in raw_for_map.columns]
                        inferred_map = infer_generic_column_mapping(
                            raw_for_map, decimal=str(st.session_state["decimal"])
                        )
                        if inferred_map.get("layout") == "long":
                            st.info(
                                "Detected long-format ICP-OES / ICP-MS table (auto-pivoted by sample & element/wavelength).",
                                icon=":material/pivot_table_chart:",
                            )
                        col_map_nonce = int(st.session_state.get("col_map_nonce", 0))
                        opt_cols = ["(None)"] + all_cols

                        def _meta_idx(key: str, options: List[str], fallback: Optional[str]) -> int:
                            cur = st.session_state.get(key)
                            target = cur if (cur is not None and cur in options) else fallback
                            if target is not None and target in options:
                                return options.index(target)
                            return 0

                        mc1, mc2, mc3, mc4, mc5 = st.columns(5)
                        sel_sample_col = mc1.selectbox(
                            "Sample ID",
                            options=all_cols,
                            index=_meta_idx("sample_col", all_cols, inferred_map["sample_col"]),
                            key=f"cmap_sample_{col_map_nonce}",
                        )
                        sel_type_col = mc2.selectbox(
                            "Type",
                            options=opt_cols,
                            index=_meta_idx("type_col", opt_cols, inferred_map["type_col"]),
                            key=f"cmap_type_{col_map_nonce}",
                        )
                        sel_level_col = mc3.selectbox(
                            "Level",
                            options=opt_cols,
                            index=_meta_idx("level_col", opt_cols, inferred_map["level_col"]),
                            key=f"cmap_level_{col_map_nonce}",
                        )
                        sel_dil_col = mc4.selectbox(
                            "Dilution",
                            options=opt_cols,
                            index=_meta_idx("dilution_col", opt_cols, inferred_map["dilution_col"]),
                            key=f"cmap_dil_{col_map_nonce}",
                        )
                        sel_cmt_col = mc5.selectbox(
                            "Comment",
                            options=opt_cols,
                            index=_meta_idx("comment_col", opt_cols, inferred_map["comment_col"]),
                            key=f"cmap_cmt_{col_map_nonce}",
                        )

                        chosen_meta: set[str] = {
                            str(c)
                            for c in (sel_sample_col, sel_type_col, sel_level_col, sel_dil_col, sel_cmt_col)
                            if c is not None and c != "(None)"
                        }
                        use_saved_roles = bool(st.session_state["col_map_custom"])
                        roles_df = build_generic_column_roles_df(
                            raw_for_map,
                            meta_cols=chosen_meta,
                            analyte_cols=list(st.session_state["analyte_cols"]) if use_saved_roles else None,
                            istd_cols=list(st.session_state["istd_cols"]) if use_saved_roles else None,
                            decimal=str(st.session_state["decimal"]),
                        )
                        edited_roles = st.data_editor(
                            roles_df,
                            hide_index=True,
                            width="stretch",
                            key=f"generic_col_roles_{col_map_nonce}",
                            column_config={
                                "Column": st.column_config.TextColumn("Column", disabled=True),
                                "First Value": st.column_config.TextColumn("First Value", disabled=True),
                                "Detected": st.column_config.TextColumn("Detected", disabled=True),
                                "Role": st.column_config.SelectboxColumn("Role", options=["Analyte", "ISTD", "Ignore"]),
                            },
                        )
                        cb1, cb2, _ = st.columns([1.4, 1.4, 2.5])
                        if cb1.button(
                            "Apply column mapping",
                            type="primary",
                            icon=":material/check:",
                            key="btn_apply_col_map",
                        ):
                            new_analytes, new_istds = extract_generic_column_roles_from_df(edited_roles)
                            st.session_state["sample_col"] = sel_sample_col
                            st.session_state["type_col"] = None if sel_type_col in (None, "(None)") else sel_type_col
                            st.session_state["level_col"] = None if sel_level_col in (None, "(None)") else sel_level_col
                            st.session_state["dilution_col"] = None if sel_dil_col in (None, "(None)") else sel_dil_col
                            st.session_state["comment_col"] = None if sel_cmt_col in (None, "(None)") else sel_cmt_col
                            st.session_state["analyte_cols"] = new_analytes
                            st.session_state["istd_cols"] = new_istds
                            st.session_state["col_map_custom"] = True
                            # Reset manual ISTD pairings so promoted/changed ISTDs auto-pair cleanly
                            st.session_state["analyte_to_is"] = {}
                            st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
                            st.session_state["method_editor_nonce"] = (
                                int(st.session_state.get("method_editor_nonce", 0)) + 1
                            )
                            st.session_state["_pending_toast"] = (
                                f"Mapped {len(new_analytes)} analyte(s) and {len(new_istds)} ISTD(s)."
                            )
                            st.rerun()
                        if cb2.button(
                            "Reset to auto-detect",
                            icon=":material/restart_alt:",
                            key="btn_reset_col_map",
                        ):
                            st.session_state["sample_col"] = None
                            st.session_state["type_col"] = None
                            st.session_state["level_col"] = None
                            st.session_state["dilution_col"] = None
                            st.session_state["comment_col"] = None
                            st.session_state["analyte_cols"] = []
                            st.session_state["istd_cols"] = []
                            st.session_state["col_map_custom"] = False
                            st.session_state["analyte_to_is"] = {}
                            st.session_state["col_map_nonce"] = col_map_nonce + 1
                            st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
                            st.session_state["method_editor_nonce"] = (
                                int(st.session_state.get("method_editor_nonce", 0)) + 1
                            )
                            st.rerun()

            if batch is not None:
                with st.expander("Detected analytes & ISTD mapping", expanded=True, icon=":material/science:"):
                    an_rows = [
                        {
                            "Analyte": a.name,
                            "Element": a.element,
                            "Mass": a.mass,
                            "Gas Mode": a.gas_mode or "—",
                            "View Mode": a.view_mode or "—",
                            "Role": "ISTD" if a.is_internal_standard else "Analyte",
                            "Assigned ISTD": "—" if a.is_internal_standard else batch.analyte_to_is.get(a.name, "None"),
                        }
                        for a in batch.analytes.values()
                    ]
                    st.dataframe(pd.DataFrame(an_rows), width="stretch", hide_index=True)

            with st.expander("Raw input preview (first 15 rows)", expanded=False, icon=":material/preview:"):
                try:
                    raw_df = _cached_raw_preview(
                        st.session_state["counts_bytes"],
                        st.session_state["counts_name"],
                        st.session_state["counts_sheet"],
                        int(st.session_state["header_row"]),
                        st.session_state["delimiter"],
                        str(st.session_state["decimal"]),
                    )
                    st.dataframe(raw_df.head(15), width="stretch")
                except Exception as exc:
                    st.warning(f"Preview unavailable: {exc}")

            _render_step_nav(0)

    # === TAB 1: SAMPLES, PREP & TRIAGE ===
    if tab_samples.open:
        with tab_samples:
            if batch is None:
                st.warning("Load a valid counts file in Tab 0 first.")
            else:
                _render_cue(evaluate_istd_cue(batch, is_limits=qc_limits.is_recovery))

                st.subheader("Sample preparation, client names & non-destructive exclusions")
                samples_nonce = int(st.session_state.get("samples_editor_nonce", 0))
                editor_df = build_samples_editor_df(batch)

                with st.expander("Bulk prep & quick triage", expanded=False, icon=":material/bolt:"):
                    st.caption(FIELD_HELP["bulk_prep"])
                    bk1, bk2, bk3, bk4 = st.columns(4)
                    bulk_scope = bk1.selectbox(
                        "Target rows",
                        options=["UNK", "MBLK", "ALL"],
                        format_func=lambda v: {"UNK": "Unknowns (UNK)", "MBLK": "Method Blanks", "ALL": "All active"}[
                            v
                        ],
                        key="bulk_scope",
                    )
                    bulk_filter = bk2.text_input("Name contains (optional)", value="", key="bulk_name_filter")
                    bulk_matrix_sel = bk3.selectbox(
                        "Set Matrix",
                        options=["(Keep)"] + [m.value for m in SampleMatrix],
                        key="bulk_matrix",
                    )
                    bulk_pg_in = bk4.text_input("Set Prep Group (optional)", value="", key="bulk_prep_group")

                    bm1, bm2, bm3, bm4 = st.columns(4)
                    bulk_mass = bm1.number_input(
                        "Mass (g) (0 = keep)", min_value=0.0, value=0.0, format="%.4f", key="bulk_mass"
                    )
                    bulk_moist_mode = bm2.selectbox(
                        "Moisture input", options=["(Keep)", "% Humidity", "% Solids"], key="bulk_moist_mode"
                    )
                    bulk_moist_val = bm2.number_input(
                        "Moisture / Solids (%)",
                        min_value=0.0,
                        max_value=100.0,
                        value=0.0,
                        format="%.1f",
                        key="bulk_moist_val",
                    )
                    bulk_vol = bm3.number_input(
                        "Vol (mL) (0 = keep)", min_value=0.0, value=0.0, format="%.1f", key="bulk_vol"
                    )
                    bulk_df = bm4.number_input("DF (0 = keep)", min_value=0.0, value=0.0, format="%.2f", key="bulk_df")

                    ba1, ba2, _ = st.columns([1.3, 1.4, 2.5])
                    if ba1.button("Apply bulk prep", key="btn_apply_bulk_prep", icon=":material/bolt:"):
                        hum_arg: Optional[float] = None
                        if bulk_moist_mode == "% Humidity" and 0.0 <= float(bulk_moist_val) < 100.0:
                            hum_arg = float(bulk_moist_val)
                        elif bulk_moist_mode == "% Solids" and 0.0 < float(bulk_moist_val) <= 100.0:
                            hum_arg = round(100.0 - float(bulk_moist_val), 6)
                        updated_df, n_upd = apply_bulk_prep_to_df(
                            editor_df,
                            sample_type_filter=str(bulk_scope or "UNK"),
                            name_contains=str(bulk_filter),
                            matrix=None if bulk_matrix_sel in (None, "(Keep)") else str(bulk_matrix_sel),
                            prep_group=bulk_pg_in.strip() or None,
                            mass=float(bulk_mass) if float(bulk_mass) > 0.0 else None,
                            percent_humidity=hum_arg,
                            final_volume=float(bulk_vol) if float(bulk_vol) > 0.0 else None,
                            dilution_factor=float(bulk_df) if float(bulk_df) > 0.0 else None,
                        )
                        if n_upd > 0:
                            excl_ids, overrides = extract_sample_overrides_from_df(
                                batch,
                                updated_df,
                                base_batch=base_batch,
                                existing_overrides=st.session_state["sample_overrides"],
                            )
                            st.session_state["excluded_samples"] = excl_ids
                            st.session_state["sample_overrides"] = overrides
                            st.session_state["samples_editor_nonce"] = samples_nonce + 1
                            st.session_state["_pending_toast"] = f"Applied bulk prep to {n_upd} sample(s)."
                            st.rerun()
                        else:
                            st.info("No matching active rows found for bulk prep.")
                    if ba2.button("Auto-exclude washes", key="btn_auto_exclude_washes", icon=":material/filter_alt:"):
                        washed_df, n_wash = auto_exclude_washes_in_df(batch, editor_df)
                        if n_wash > 0:
                            excl_ids, overrides = extract_sample_overrides_from_df(
                                batch,
                                washed_df,
                                base_batch=base_batch,
                                existing_overrides=st.session_state["sample_overrides"],
                            )
                            st.session_state["excluded_samples"] = excl_ids
                            st.session_state["sample_overrides"] = overrides
                            st.session_state["samples_editor_nonce"] = samples_nonce + 1
                            st.session_state["_pending_toast"] = f"Excluded {n_wash} wash/rinse sample(s)."
                            st.rerun()
                        else:
                            st.info("No unexcluded wash/rinse samples detected.")

                edited = st.data_editor(
                    editor_df,
                    hide_index=True,
                    width="stretch",
                    key=f"samples_data_editor_{samples_nonce}",
                    column_config={
                        "Excluded": st.column_config.CheckboxColumn("Excluded"),
                        "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                        "Type": st.column_config.SelectboxColumn("Type", options=[t.value for t in SampleType]),
                        "Level": st.column_config.NumberColumn("Level", min_value=0.0, format="%g"),
                        "Matrix": st.column_config.SelectboxColumn("Matrix", options=[m.value for m in SampleMatrix]),
                        "Mass (g)": st.column_config.NumberColumn("Mass (g)", min_value=0.0001, format="%.4f"),
                        "% Humidity": st.column_config.NumberColumn(
                            "% Humidity", min_value=0.0, max_value=99.9, format="%.1f"
                        ),
                        "Vol (mL)": st.column_config.NumberColumn("Vol (mL)", min_value=0.1, format="%.1f"),
                        "DF": st.column_config.NumberColumn("DF", min_value=0.01, format="%.2f"),
                        "Acq. Date-Time": st.column_config.TextColumn("Acq. Date-Time", disabled=True),
                    },
                )
                if _df_has_unsaved_changes(editor_df, edited):
                    st.info(
                        "Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:"
                    )
                b1, b2, _ = st.columns([1.2, 1.2, 3.0])
                if b1.button("Apply sample edits", type="primary", icon=":material/save:"):
                    excl_ids, overrides = extract_sample_overrides_from_df(
                        batch,
                        edited,
                        base_batch=base_batch,
                        existing_overrides=st.session_state["sample_overrides"],
                    )
                    st.session_state["excluded_samples"] = excl_ids
                    st.session_state["sample_overrides"] = overrides
                    st.session_state["samples_editor_nonce"] = samples_nonce + 1
                    st.session_state["qc_targets_nonce"] = int(st.session_state.get("qc_targets_nonce", 0)) + 1
                    st.session_state["_pending_toast"] = "Updated sample preparation & exclusions."
                    st.rerun()
                if b2.button("Reset exclusions", icon=":material/restart_alt:"):
                    st.session_state["excluded_samples"] = []
                    st.session_state["excluded_cal_points"] = {}
                    st.session_state["sample_overrides"] = [
                        SampleOverride(
                            sample_id=ov.sample_id,
                            client_name=ov.client_name,
                            sample_type=ov.sample_type,
                            level=ov.level,
                            matrix=ov.matrix,
                            prep_group=ov.prep_group,
                            mass=ov.mass,
                            percent_humidity=ov.percent_humidity,
                            final_volume=ov.final_volume,
                            dilution_factor=ov.dilution_factor,
                            parent_sample_id=ov.parent_sample_id,
                            expected_concentrations=dict(ov.expected_concentrations),
                            spike_concentrations=dict(ov.spike_concentrations),
                        )
                        for ov in st.session_state["sample_overrides"]
                    ]
                    st.session_state["samples_editor_nonce"] = samples_nonce + 1
                    st.rerun()

                st.subheader("Internal standard recovery across sequence")
                st.plotly_chart(
                    build_istd_stability_figure(batch, is_limits=qc_limits.is_recovery, streamlit_theme=True),
                    width="stretch",
                )
            _render_step_nav(1)

    # === TAB 2: CALIBRATION SETUP MATRIX & BULK METHOD TABLE ===
    if tab_cal_setup.open:
        with tab_cal_setup:
            if batch is None or proc is None:
                st.warning("Load a valid counts file in Tab 0 first.")
            else:
                stds = get_calibration_standards(batch)
                quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
                istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
                cal_nonce = int(st.session_state.get("cal_editor_nonce", 0))
                method_nonce = int(st.session_state.get("method_editor_nonce", 0))

                with st.container(border=True):
                    st.subheader("Quick-populate calibration matrix")
                    cal_write_lbl = st.radio(
                        "Matrix write mode",
                        options=["Merge (preserve other standards/analytes)", "Replace entire matrix"],
                        horizontal=True,
                        key="tab2_cal_write_mode",
                        help=FIELD_HELP["cal_write_mode"],
                    )
                    cal_write_mode: Literal["replace", "merge_overwrite"] = (
                        "replace" if cal_write_lbl == "Replace entire matrix" else "merge_overwrite"
                    )
                    existing_eff_mat = st.session_state[
                        "calibration_concentrations"
                    ] or extract_calibration_concentrations_from_batch(batch)
                    has_prof_cal = bool(
                        active_profile is not None
                        and (active_profile.calibration_table or active_profile.calibration_mix_name)
                    )
                    src_cols = st.columns(3 if has_prof_cal else 2, gap="medium")

                    with src_cols[0]:
                        st.markdown("**A. Upload calibration file (`CAL.xlsx` / CSV)**")
                        up_cal_tab = st.file_uploader(
                            "Calibration file (.xlsx, .xls, .csv, .tsv)",
                            type=["xlsx", "xls", "csv", "tsv"],
                            key=f"tab2_cal_up_{int(st.session_state['uploader_nonce'])}",
                            help=FIELD_HELP["cal_file_upload_tab"],
                        )
                        if up_cal_tab is not None and st.button(
                            "Load calibration file into matrix",
                            key="btn_load_cal_matrix",
                            icon=":material/upload_file:",
                            width="stretch",
                        ):
                            raw_cal = up_cal_tab.getvalue()
                            try:
                                cal_mat, istd_updates = parse_calibration_file_to_matrix(
                                    batch, raw_cal, up_cal_tab.name
                                )
                                if not cal_mat:
                                    st.warning(
                                        "No matching standard/analyte concentrations found. "
                                        "Confirm CalBlk/CalStd types and Levels in Tab 1."
                                    )
                                else:
                                    st.session_state["calibration_concentrations"] = merge_calibration_matrices(
                                        existing_eff_mat, cal_mat, mode=cal_write_mode
                                    )
                                    if cal_write_mode == "replace":
                                        st.session_state["standard_mix_name"] = None
                                        st.session_state["standard_mix_mode"] = "nominal"
                                        st.session_state["standard_mix_levels"] = {}
                                    if istd_updates:
                                        st.session_state["analyte_to_is"] = {
                                            **st.session_state["analyte_to_is"],
                                            **istd_updates,
                                        }
                                    if up_cal_tab.name.lower().endswith((".xlsx", ".xls")):
                                        st.session_state["cal_bytes"] = raw_cal
                                        st.session_state["cal_name"] = up_cal_tab.name
                                    st.session_state["cal_editor_nonce"] = cal_nonce + 1
                                    st.session_state["method_editor_nonce"] = method_nonce + 1
                                    st.session_state["_pending_toast"] = (
                                        f"Loaded calibration matrix for {len(cal_mat)} standard(s)."
                                    )
                                    st.rerun()
                            except Exception as exc:
                                st.error(f"Could not parse calibration file: {exc}")

                    with src_cols[1]:
                        st.markdown("**B. Generate from `StandardMix`**")
                        all_mixes: Dict[str, StandardMix] = {**BUILTIN_STANDARD_MIXES}
                        if active_profile is not None and active_profile.standard_mixes:
                            all_mixes.update(active_profile.standard_mixes)
                        mix_keys = list(all_mixes.keys())
                        cur_mix_key = st.session_state["standard_mix_name"] or mix_keys[0]
                        sel_mix_key = st.selectbox(
                            "StandardMix preset",
                            options=mix_keys,
                            index=mix_keys.index(cur_mix_key) if cur_mix_key in mix_keys else 0,
                            key="tab2_mix_select",
                            help=FIELD_HELP["standard_mix"],
                        )
                        mix_mode_lbl = st.radio(
                            "Input mode",
                            options=["Nominal (ug/L)", "Stock Dilution Factor"],
                            horizontal=True,
                            key="tab2_mix_mode",
                            help=FIELD_HELP["standard_mix_mode"],
                        )
                        mix_mode: Literal["nominal", "dilution"] = (
                            "dilution" if mix_mode_lbl == "Stock Dilution Factor" else "nominal"
                        )
                        if stds:
                            mix_rows_init = [
                                {
                                    "Sample ID": str(s.sample_id),
                                    "Level": float(s.level) if s.level is not None else None,
                                    "Value": float(st.session_state["standard_mix_levels"].get(s.sample_id, 0.0)),
                                }
                                for s in stds
                            ]
                            edited_mix_lvls = st.data_editor(
                                pd.DataFrame(mix_rows_init),
                                hide_index=True,
                                width="stretch",
                                key=f"tab2_mix_lvls_{cal_nonce}",
                                column_config={
                                    "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                                    "Level": st.column_config.NumberColumn("Level", disabled=True, format="%g"),
                                    "Value": st.column_config.NumberColumn(
                                        "DF" if mix_mode == "dilution" else "Nominal (ug/L)",
                                        min_value=0.0,
                                        format="%g",
                                    ),
                                },
                            )
                            if (
                                st.button(
                                    "Fill matrix from StandardMix",
                                    key="btn_fill_mix_matrix",
                                    icon=":material/auto_fix_high:",
                                    width="stretch",
                                )
                                and sel_mix_key is not None
                            ):
                                picked_mix_obj = all_mixes[sel_mix_key]
                                lvl_map = {
                                    str(r["Sample ID"]): float(r["Value"])
                                    for _, r in edited_mix_lvls.iterrows()
                                    if pd.notna(r.get("Value"))
                                }
                                gen_mat = build_standard_mix_matrix(batch, picked_mix_obj, lvl_map, mode=mix_mode)
                                st.session_state["standard_mix_name"] = sel_mix_key
                                st.session_state["standard_mix_mode"] = mix_mode
                                st.session_state["standard_mix_levels"] = lvl_map
                                st.session_state["calibration_concentrations"] = merge_calibration_matrices(
                                    existing_eff_mat, gen_mat, mode=cal_write_mode
                                )
                                st.session_state["cal_editor_nonce"] = cal_nonce + 1
                                st.session_state["_pending_toast"] = (
                                    f"Generated matrix from {sel_mix_key} for {len(gen_mat)} standard(s)."
                                )
                                st.rerun()
                        else:
                            st.info("Classify CalBlk/CalStd samples in Tab 1 to use StandardMix.")

                    if has_prof_cal and active_profile is not None:
                        with src_cols[2]:
                            st.markdown("**C. Apply from `LabProfile`**")
                            if active_profile.calibration_mix_name:
                                st.caption(
                                    f"Profile **{active_profile.name}** uses mix "
                                    f"**{active_profile.calibration_mix_name}** "
                                    f"({active_profile.calibration_mix_mode}) + "
                                    f"**{len(active_profile.calibration_table)}** override level(s)."
                                )
                            else:
                                st.caption(
                                    f"Profile **{active_profile.name}** defines "
                                    f"**{len(active_profile.calibration_table)}** calibration level(s)."
                                )
                            if profile_cal_matches:
                                st.success(f"Auto-matched **{len(profile_cal_matches)}** standard(s) on load.")
                            if st.button(
                                "Apply / Re-infer from LabProfile",
                                key="btn_apply_profile_cal",
                                icon=":material/badge:",
                                width="stretch",
                            ):
                                matched = active_profile.apply_calibration_table(batch, overwrite=True)
                                st.session_state["calibration_concentrations"] = (
                                    extract_calibration_concentrations_from_batch(batch)
                                )
                                st.session_state["cal_editor_nonce"] = cal_nonce + 1
                                st.session_state["_pending_toast"] = (
                                    f"Matched {len(matched)} standard(s) from LabProfile."
                                )
                                st.rerun()

                st.subheader("1. Calibration concentration matrix (ug/L)")
                st.caption(FIELD_HELP["cal_matrix"])
                if not stds:
                    st.warning(
                        "No active calibration blank/standard rows (`CalBlk` / `CalStd`) found. "
                        "Classify your calibration rows in **Tab 1: Samples & prep** first."
                    )
                else:
                    mat_df = build_calibration_matrix_df(batch)
                    mat_col_cfg: Dict[str, Any] = {
                        "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                    }
                    for s in stds:
                        lbl = (
                            f"{s.sample_id} (L{int(s.level)})"
                            if (s.level is not None and float(s.level).is_integer())
                            else (f"{s.sample_id} (L{s.level:g})" if s.level is not None else str(s.sample_id))
                        )
                        mat_col_cfg[str(s.sample_id)] = st.column_config.NumberColumn(lbl, min_value=0.0, format="%.4g")
                    edited_mat = st.data_editor(
                        mat_df,
                        hide_index=True,
                        width="stretch",
                        key=f"cal_matrix_editor_{cal_nonce}",
                        column_config=mat_col_cfg,
                    )
                    if _df_has_unsaved_changes(mat_df, edited_mat):
                        st.info(
                            "Unsaved table edits — click Apply below before switching tabs.",
                            icon=":material/edit_note:",
                        )
                    cm1, cm2, _ = st.columns([1.4, 1.4, 2.5])
                    if cm1.button(
                        "Apply calibration matrix",
                        type="primary",
                        icon=":material/save:",
                        key="btn_apply_cal_matrix",
                    ):
                        try:
                            new_mat = extract_calibration_matrix_from_df(batch, edited_mat)
                            st.session_state["calibration_concentrations"] = new_mat
                            st.session_state["_pending_toast"] = (
                                f"Saved calibration concentrations for {len(new_mat)} standard(s)."
                            )
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                    if cm2.button(
                        "Reset matrix overrides",
                        icon=":material/restart_alt:",
                        key="btn_reset_cal_matrix",
                    ):
                        st.session_state["calibration_concentrations"] = {}
                        st.session_state["cal_editor_nonce"] = cal_nonce + 1
                        st.rerun()

                st.subheader("2. Bulk analyte method table (ISTD, weighting & LoQ)")
                st.caption(FIELD_HELP["analyte_method_table"])
                wt_opts = list(VALID_WEIGHTINGS)
                cur_wt = st.session_state["default_weighting"]
                sel_wt = st.selectbox(
                    "Global default weighting",
                    options=wt_opts,
                    index=wt_opts.index(cur_wt) if cur_wt in wt_opts else 1,
                    key="tab2_default_wt",
                    help=FIELD_HELP["default_weighting"],
                )
                if sel_wt is not None:
                    st.caption(WEIGHTING_DESCRIPTIONS.get(sel_wt, ""))
                    if sel_wt != st.session_state["default_weighting"]:
                        st.session_state["default_weighting"] = sel_wt
                        st.rerun()

                if quant_analytes:
                    method_df = build_analyte_method_df(
                        batch, st.session_state["default_weighting"], st.session_state["instrument_loqs"]
                    )
                    edited_method = st.data_editor(
                        method_df,
                        hide_index=True,
                        width="stretch",
                        key=f"method_editor_{method_nonce}",
                        column_config={
                            "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                            "Element": st.column_config.TextColumn("Element", disabled=True),
                            "Gas Mode": st.column_config.TextColumn("Gas Mode", disabled=True),
                            "Assigned ISTD": st.column_config.SelectboxColumn(
                                "Assigned ISTD", options=["(None)"] + istd_names
                            ),
                            "Weighting": st.column_config.SelectboxColumn(
                                "Weighting", options=["(default)"] + list(VALID_WEIGHTINGS)
                            ),
                            "LoQ (ug/L)": st.column_config.NumberColumn("LoQ (ug/L)", min_value=0.0, format="%.4f"),
                        },
                    )
                    if _df_has_unsaved_changes(method_df, edited_method):
                        st.info(
                            "Unsaved table edits — click Apply below before switching tabs.",
                            icon=":material/edit_note:",
                        )
                    mm1, mm2, mm3, mm4 = st.columns([1.3, 1.3, 1.3, 1.3])
                    if mm1.button(
                        "Apply analyte settings",
                        type="primary",
                        icon=":material/check:",
                        key="btn_apply_method_table",
                    ):
                        new_is_map, new_wt_map, new_loqs = extract_analyte_method_from_df(edited_method)
                        st.session_state["analyte_to_is"] = new_is_map
                        st.session_state["analyte_weightings"] = new_wt_map
                        st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **new_loqs}
                        st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                        st.session_state["_pending_toast"] = "Updated analyte ISTDs, weightings, and LoQs."
                        st.rerun()
                    if mm2.button(
                        "Auto-assign best ISTD",
                        icon=":material/hub:",
                        key="btn_tab2_auto_istd",
                        help=FIELD_HELP["auto_assign_istd"],
                    ):
                        auto_map = auto_assign_best_istds(batch)
                        if auto_map:
                            st.session_state["analyte_to_is"] = auto_map
                            st.session_state["method_editor_nonce"] = method_nonce + 1
                            st.session_state["_pending_toast"] = f"Auto-assigned ISTDs for {len(auto_map)} analyte(s)."
                            st.rerun()
                        else:
                            st.info("No ISTD columns available. Mark one or more ISTD columns in Tab 0 first.")
                    if mm3.button(
                        "Suggest LoQs from blanks",
                        icon=":material/auto_fix_high:",
                        key="btn_tab2_suggest_loq",
                    ):
                        sugg = suggest_loqs_from_blanks(batch, proc)
                        if sugg:
                            st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **sugg}
                            st.session_state["method_editor_nonce"] = method_nonce + 1
                            st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                            st.session_state["_pending_toast"] = f"Suggested LoQs for {len(sugg)} analyte(s)."
                            st.rerun()
                        else:
                            st.info("Need ≥ 2 calibration blanks (CalBlk) to estimate blank-based LoQs.")
                    if mm4.button(
                        "Set LoQ = lowest std",
                        icon=":material/vertical_align_bottom:",
                        key="btn_tab2_loq_lowest_std",
                        help=FIELD_HELP["loq_lowest_std"],
                    ):
                        low_loqs = suggest_loqs_from_lowest_std(batch)
                        if low_loqs:
                            st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **low_loqs}
                            st.session_state["method_editor_nonce"] = method_nonce + 1
                            st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                            st.session_state["_pending_toast"] = f"Set lowest-std LoQs for {len(low_loqs)} analyte(s)."
                            st.rerun()
                        else:
                            st.info("No positive calibration standards found to derive LoQs.")

                with st.expander("Save current setup as LabProfile (.toml)", expanded=False, icon=":material/badge:"):
                    st.caption(FIELD_HELP["lab_profile_export"])
                    eff_mix_name = st.session_state.get("standard_mix_name") or (
                        active_profile.calibration_mix_name if active_profile is not None else None
                    )
                    eff_mix_mode: Literal["nominal", "dilution"] = (
                        "dilution"
                        if (
                            st.session_state.get("standard_mix_name")
                            and st.session_state.get("standard_mix_mode") == "dilution"
                        )
                        or (
                            not st.session_state.get("standard_mix_name")
                            and active_profile is not None
                            and active_profile.calibration_mix_mode == "dilution"
                        )
                        else "nominal"
                    )
                    eff_mix_levels = st.session_state.get("standard_mix_levels") or (
                        active_profile.calibration_mix_levels if active_profile is not None else None
                    )
                    quick_profile = LabProfile.from_batch(
                        batch,
                        proc,
                        name=str(st.session_state["lab_name"]).strip() or "My ICP Laboratory",
                        short_name=str(st.session_state["lab_short_name"]).strip() or None,
                        instrument_loqs=st.session_state["instrument_loqs"],
                        qc_limits=st.session_state["qc_limits"],
                        standard_mixes=active_profile.standard_mixes if active_profile is not None else None,
                        standard_mix_name=eff_mix_name,
                        standard_mix_mode=eff_mix_mode,
                        standard_mix_levels=eff_mix_levels,
                        high_analytes=st.session_state["high_analytes"],
                        low_analytes=st.session_state["low_analytes"],
                        high_units=str(st.session_state["high_units"]),
                        low_units=str(st.session_state["low_units"]),
                    )
                    prof_slug = (quick_profile.short_name or quick_profile.name).replace(" ", "_").lower()
                    st.download_button(
                        "Download LabProfile (.toml)",
                        data=quick_profile.to_toml().encode("utf-8"),
                        file_name=f"{prof_slug}_lab_profile.toml",
                        mime="text/plain",
                        icon=":material/download:",
                        key="tab2_dl_lab_profile",
                    )
            _render_step_nav(2)

    # === TAB 3: CURVES & FIT ===
    if tab_curves.open:
        with tab_curves:
            if batch is None or proc is None:
                st.warning("Load a valid counts file in Tab 0 first.")
            else:
                _render_cue(
                    evaluate_calibration_cue(proc, min_r2=qc_limits.min_r2, max_re_pct=qc_limits.max_cal_re_pct)
                )

                cal_df = get_calibration_summary(proc)
                if not cal_df.empty:
                    st.subheader("Calibration summary")
                    st.dataframe(cal_df, width="stretch", hide_index=True)

                quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
                istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
                if quant_analytes:
                    flagged_analytes = [
                        name
                        for name in quant_analytes
                        if (m := proc.calibration_models.get(name)) is None
                        or not m.fit_successful
                        or m.r_squared < qc_limits.min_r2
                        or any(v is not None and abs(v) > qc_limits.max_cal_re_pct for v in m.pct_re.values())
                    ]
                    tb1, tb2, tb3, tb4, tb5 = st.columns([1.8, 0.7, 0.7, 1.0, 1.1])
                    flagged_only = tb4.checkbox(
                        f"Flagged only ({len(flagged_analytes)})",
                        value=False,
                        key="tab3_flagged_only",
                    )
                    inspect_opts = flagged_analytes if (flagged_only and flagged_analytes) else quant_analytes
                    cur_sel = st.session_state.get("tab3_selected_analyte")
                    if cur_sel not in inspect_opts:
                        cur_sel = inspect_opts[0]
                        st.session_state["tab3_selected_analyte"] = cur_sel
                    cur_idx = inspect_opts.index(cur_sel)
                    if tb2.button("Prev", key="btn_prev_analyte", icon=":material/chevron_left:", width="stretch"):
                        st.session_state["tab3_selected_analyte"] = inspect_opts[(cur_idx - 1) % len(inspect_opts)]
                        st.rerun()
                    if tb3.button("Next", key="btn_next_analyte", icon=":material/chevron_right:", width="stretch"):
                        st.session_state["tab3_selected_analyte"] = inspect_opts[(cur_idx + 1) % len(inspect_opts)]
                        st.rerun()
                    sel_an = tb1.selectbox(
                        "Inspect analyte curve & points",
                        options=inspect_opts,
                        index=cur_idx,
                        label_visibility="collapsed",
                    )
                    if sel_an is not None and sel_an != st.session_state.get("tab3_selected_analyte"):
                        st.session_state["tab3_selected_analyte"] = sel_an
                    with tb5:
                        log_scale = st.checkbox(
                            "Log–Log axes", value=False, key="tab3_log_scale", help=FIELD_HELP["log_scale"]
                        )
                        show_unknowns = st.checkbox(
                            "Overlay unknowns", value=True, key="tab3_show_unknowns", help=FIELD_HELP["show_unknowns"]
                        )

                    if sel_an is not None:
                        c_l, c_r = st.columns([1.2, 1.0])
                        with c_l:
                            st.plotly_chart(
                                build_calibration_figure(
                                    proc,
                                    sel_an,
                                    max_re_pct=qc_limits.max_cal_re_pct,
                                    streamlit_theme=True,
                                    log_scale=log_scale,
                                    show_unknowns=show_unknowns,
                                    batch=batch,
                                ),
                                width="stretch",
                            )
                        with c_r:
                            an_wt_opts = ["(default)"] + list(VALID_WEIGHTINGS)
                            cur_an_wt = st.session_state["analyte_weightings"].get(sel_an, "(default)")
                            new_an_wt = st.selectbox(
                                f"Weighting override for {sel_an}",
                                options=an_wt_opts,
                                index=an_wt_opts.index(cur_an_wt) if cur_an_wt in an_wt_opts else 0,
                            )
                            is_opts = ["(None)"] + istd_names
                            cur_is = batch.analyte_to_is.get(sel_an, "(None)")
                            new_is = st.selectbox(
                                f"Internal standard for {sel_an}",
                                options=is_opts,
                                index=is_opts.index(cur_is) if cur_is in is_opts else 0,
                            )

                            pts_df = build_calibration_points_df(batch, proc, sel_an)
                            if not pts_df.empty:
                                edited_pts = st.data_editor(
                                    pts_df,
                                    hide_index=True,
                                    width="stretch",
                                    key=f"cal_pts_{sel_an}",
                                    column_config={
                                        "Include": st.column_config.CheckboxColumn("Include"),
                                        "Standard ID": st.column_config.TextColumn("Standard ID", disabled=True),
                                        "Nominal (ug/L)": st.column_config.NumberColumn(
                                            "Nominal (ug/L)", disabled=True, format="%.2f"
                                        ),
                                        "IS Ratio": st.column_config.NumberColumn(
                                            "IS Ratio", disabled=True, format="%.5f"
                                        ),
                                        "Back-Calc (ug/L)": st.column_config.NumberColumn(
                                            "Back-Calc (ug/L)", disabled=True, format="%.3f"
                                        ),
                                        "%RE": st.column_config.NumberColumn("%RE", disabled=True, format="%.1f"),
                                    },
                                )
                            else:
                                edited_pts = pd.DataFrame()

                            if st.button(
                                f"Apply {sel_an} calibration settings", type="primary", icon=":material/check:"
                            ):
                                wt_map = dict(st.session_state["analyte_weightings"])
                                if new_an_wt == "(default)" or new_an_wt is None:
                                    wt_map.pop(sel_an, None)
                                else:
                                    wt_map[sel_an] = new_an_wt
                                st.session_state["analyte_weightings"] = wt_map
                                if new_is is not None:
                                    is_map = dict(st.session_state["analyte_to_is"])
                                    is_map[sel_an] = "" if new_is == "(None)" else new_is
                                    st.session_state["analyte_to_is"] = is_map
                                if not edited_pts.empty:
                                    excl_map = {k: list(v) for k, v in st.session_state["excluded_cal_points"].items()}
                                    dropped = [
                                        str(r["Standard ID"])
                                        for _, r in edited_pts.iterrows()
                                        if not bool(r["Include"])
                                    ]
                                    if dropped:
                                        excl_map[sel_an] = dropped
                                    else:
                                        excl_map.pop(sel_an, None)
                                    st.session_state["excluded_cal_points"] = excl_map
                                st.rerun()
            _render_step_nav(3)

    # === TAB 4: QA/QC & DIAGNOSTICS ===
    if tab_qc.open:
        with tab_qc:
            if batch is None:
                st.warning("Load a valid counts file in Tab 0 first.")
            else:
                with st.expander("ISO 17025 / EPA QA/QC limits", expanded=False, icon=":material/tune:"):
                    lc1, lc2, lc3, lc4 = st.columns(4)
                    is_lo = lc1.number_input("ISTD Low (%)", value=float(qc_limits.is_recovery[0]), step=5.0)
                    is_hi = lc1.number_input("ISTD High (%)", value=float(qc_limits.is_recovery[1]), step=5.0)
                    ccv_lo = lc2.number_input("CCV Low (%)", value=float(qc_limits.ccv[0]), step=1.0)
                    ccv_hi = lc2.number_input("CCV High (%)", value=float(qc_limits.ccv[1]), step=1.0)
                    crm_lo = lc3.number_input("CRM Low (%)", value=float(qc_limits.crm[0]), step=1.0)
                    crm_hi = lc3.number_input("CRM High (%)", value=float(qc_limits.crm[1]), step=1.0)
                    rpd_max = lc4.number_input("Max DUP RPD (%)", value=float(qc_limits.dup_rpd_max), step=1.0)
                    min_r2 = lc4.number_input("Min R²", value=float(qc_limits.min_r2), step=0.001, format="%.3f")
                    if st.button("Apply QC limits", icon=":material/save:"):
                        st.session_state["qc_limits"] = QCLimits(
                            is_recovery=(float(is_lo), float(is_hi)),
                            ccv=(float(ccv_lo), float(ccv_hi)),
                            crm=(float(crm_lo), float(crm_hi)),
                            spike=qc_limits.spike,
                            dup_rpd_max=float(rpd_max),
                            max_rsd_pct=qc_limits.max_rsd_pct,
                            min_r2=float(min_r2),
                            max_cal_re_pct=qc_limits.max_cal_re_pct,
                            max_low_std_re_pct=qc_limits.max_low_std_re_pct,
                        )
                        st.rerun()

                qc_targets_df = build_qc_targets_df(batch)
                if not qc_targets_df.empty:
                    has_empty_qc = any(
                        not (s.expected_concentrations or s.known_concentrations)
                        if s.sample_type == SampleType.QC
                        else not s.spike_concentrations
                        for s in batch.samples
                        if not s.excluded and s.sample_type in (SampleType.QC, SampleType.SPIKE)
                    )
                    with st.expander(
                        "QC & Matrix Spike targets (ug/L)",
                        expanded=has_empty_qc,
                        icon=":material/target:",
                    ):
                        st.caption(FIELD_HELP["qc_targets"])
                        stds_for_qc = [
                            s for s in get_calibration_standards(batch) if s.sample_type == SampleType.STANDARD
                        ]
                        qc_nonce = int(st.session_state.get("qc_targets_nonce", 0))
                        if stds_for_qc:
                            qf1, qf2, _ = st.columns([1.4, 1.4, 2.2])
                            src_std_id = qf1.selectbox(
                                "Copy concentrations from standard",
                                options=[s.sample_id for s in stds_for_qc],
                                key=f"qc_copy_std_{qc_nonce}",
                            )
                            if (
                                qf2.button(
                                    "Fill QC rows from standard",
                                    key="btn_fill_qc_from_std",
                                    icon=":material/content_copy:",
                                )
                                and src_std_id is not None
                            ):
                                qc_only_ids = [
                                    str(r["Sample ID"])
                                    for _, r in qc_targets_df.iterrows()
                                    if str(r["Type"]) == SampleType.QC.value
                                ]
                                populated = populate_qc_targets_from_standard(batch, qc_only_ids, src_std_id)
                                if populated:
                                    st.session_state["sample_overrides"] = merge_qc_targets_into_overrides(
                                        st.session_state["sample_overrides"], populated, {}
                                    )
                                    st.session_state["qc_targets_nonce"] = qc_nonce + 1
                                    st.session_state["_pending_toast"] = (
                                        f"Filled {len(populated)} QC row(s) from {src_std_id}."
                                    )
                                    st.rerun()

                        qc_col_cfg: Dict[str, Any] = {
                            "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                            "Type": st.column_config.TextColumn("Type", disabled=True),
                            "Parent ID": st.column_config.TextColumn("Parent ID", disabled=True),
                        }
                        for c_name in qc_targets_df.columns:
                            if c_name not in qc_col_cfg:
                                qc_col_cfg[str(c_name)] = st.column_config.NumberColumn(
                                    str(c_name), min_value=0.0, format="%.4g"
                                )
                        edited_qc_targets = st.data_editor(
                            qc_targets_df,
                            hide_index=True,
                            width="stretch",
                            key=f"qc_targets_editor_{qc_nonce}",
                            column_config=qc_col_cfg,
                        )
                        if _df_has_unsaved_changes(qc_targets_df, edited_qc_targets):
                            st.info(
                                "Unsaved table edits — click Apply below before switching tabs.",
                                icon=":material/edit_note:",
                            )
                        if st.button(
                            "Apply QC targets",
                            type="primary",
                            icon=":material/save:",
                            key="btn_apply_qc_targets",
                        ):
                            exp_map, spk_map = extract_qc_targets_from_df(batch, edited_qc_targets)
                            st.session_state["sample_overrides"] = merge_qc_targets_into_overrides(
                                st.session_state["sample_overrides"], exp_map, spk_map
                            )
                            st.session_state["qc_targets_nonce"] = qc_nonce + 1
                            st.session_state["_pending_toast"] = "Saved QC & Matrix Spike target concentrations."
                            st.rerun()

                k1, k2, k3 = st.columns(3)
                n_qc_tot = len(qc_df)
                n_qc_pass = int((qc_df["Status"] == "PASS").sum()) if not qc_df.empty else 0
                k1.metric("QA/QC Evaluations", n_qc_tot)
                k2.metric("Pass Rate", f"{(n_qc_pass / n_qc_tot) * 100:.1f}%" if n_qc_tot else "N/A")
                k3.metric("Diagnostic Alerts", len(alerts))

                if not qc_df.empty:
                    st.plotly_chart(build_qc_summary_figure(qc_df, streamlit_theme=True), width="stretch")
                    st.subheader("QA/QC table")
                    st.dataframe(qc_df, width="stretch", hide_index=True)

                st.subheader("Diagnostic alerts")
                alerts_df = diagnostics_to_dataframe(alerts)
                if alerts_df.empty:
                    st.success("Zero diagnostic alerts raised.", icon=":material/check_circle:")
                else:
                    st.dataframe(alerts_df, width="stretch", hide_index=True)
            _render_step_nav(4)

    # === TAB 5: RESULTS, LoQ & DILUTIONS ===
    if tab_results.open:
        with tab_results:
            if batch is None or proc is None:
                st.warning("Load and calibrate a batch first.")
            else:
                _render_cue(evaluate_overrange_cue(batch, proc))
                quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]

                with st.container(border=True):
                    st.subheader("Reporting mode & units")
                    rm_opts: List[Literal["standard", "split_dilution", "multidilution"]] = [
                        "standard",
                        "split_dilution",
                        "multidilution",
                    ]
                    cur_rm = st.session_state["report_mode"]
                    sel_rm = st.selectbox(
                        "Report mode",
                        options=rm_opts,
                        index=rm_opts.index(cur_rm) if cur_rm in rm_opts else 0,
                        help=FIELD_HELP["report_mode"],
                    )
                    if sel_rm is not None:
                        st.caption(REPORT_MODE_DESCRIPTIONS[sel_rm])
                        if sel_rm != st.session_state["report_mode"]:
                            st.session_state["report_mode"] = sel_rm
                            st.rerun()

                    if st.session_state["report_mode"] == "split_dilution":
                        sc1, sc2 = st.columns(2)
                        h_sel = sc1.multiselect(
                            "High-concentration analytes (diluted)",
                            options=quant_analytes,
                            default=[a for a in st.session_state["high_analytes"] if a in quant_analytes],
                        )
                        l_sel = sc2.multiselect(
                            "Low-concentration trace analytes (undiluted)",
                            options=quant_analytes,
                            default=[a for a in st.session_state["low_analytes"] if a in quant_analytes],
                        )
                        if h_sel != st.session_state["high_analytes"] or l_sel != st.session_state["low_analytes"]:
                            st.session_state["high_analytes"] = list(h_sel)
                            st.session_state["low_analytes"] = list(l_sel)
                            st.rerun()
                    else:
                        u_opts = ["Auto", "ug/L", "mg/L", "mg/kg", "g/kg", "% w/w", "ug", "mg"]
                        cur_u = st.session_state["unit"] or "Auto"
                        sel_u = st.selectbox(
                            "Output unit", options=u_opts, index=u_opts.index(cur_u) if cur_u in u_opts else 0
                        )
                        new_u = None if sel_u in (None, "Auto") else sel_u
                        if new_u != st.session_state["unit"]:
                            st.session_state["unit"] = new_u
                            st.rerun()

                    avail_prep_groups = sorted(
                        {
                            str(s.prep_group).strip()
                            for s in batch.samples
                            if not s.excluded and s.prep_group and str(s.prep_group).strip()
                        }
                    )
                    if st.session_state["report_mode"] != "split_dilution" or avail_prep_groups:
                        oc1, oc2 = st.columns(2)
                        if st.session_state["report_mode"] != "split_dilution":
                            sel_rep_an = oc1.multiselect(
                                "Reported analytes (blank = all)",
                                options=quant_analytes,
                                default=[a for a in st.session_state["report_analytes"] if a in quant_analytes],
                                help=FIELD_HELP["report_analytes"],
                                key="tab5_report_analytes",
                            )
                            if list(sel_rep_an) != st.session_state["report_analytes"]:
                                st.session_state["report_analytes"] = list(sel_rep_an)
                                st.rerun()
                        if avail_prep_groups:
                            sel_pgs = oc2.multiselect(
                                "Filter by Prep Group (blank = all)",
                                options=avail_prep_groups,
                                default=[
                                    pg for pg in st.session_state["report_prep_groups"] if pg in avail_prep_groups
                                ],
                                help=FIELD_HELP["report_prep_groups"],
                                key="tab5_report_prep_groups",
                            )
                            if list(sel_pgs) != st.session_state["report_prep_groups"]:
                                st.session_state["report_prep_groups"] = list(sel_pgs)
                                st.rerun()

                st.subheader("Instrumental LoQs (ug/L)")
                loq_nonce = int(st.session_state.get("loq_editor_nonce", 0))
                loq_df = pd.DataFrame(
                    [
                        {"Analyte": a, "Instrument LoQ (ug/L)": float(st.session_state["instrument_loqs"].get(a, 0.1))}
                        for a in quant_analytes
                    ]
                )
                edited_loqs = st.data_editor(
                    loq_df,
                    hide_index=True,
                    width="stretch",
                    key=f"loq_editor_{loq_nonce}",
                    column_config={
                        "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                        "Instrument LoQ (ug/L)": st.column_config.NumberColumn(
                            "Instrument LoQ (ug/L)", min_value=0.0, format="%.4f"
                        ),
                    },
                )
                if _df_has_unsaved_changes(loq_df, edited_loqs):
                    st.info(
                        "Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:"
                    )
                lc_a, lc_b, lc_c, _ = st.columns([1.1, 1.3, 1.3, 1.5])
                if lc_a.button("Apply LoQs", type="primary", icon=":material/save:"):
                    st.session_state["instrument_loqs"] = {
                        str(r["Analyte"]): float(r["Instrument LoQ (ug/L)"]) for _, r in edited_loqs.iterrows()
                    }
                    st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
                    st.session_state["loq_editor_nonce"] = loq_nonce + 1
                    st.rerun()
                if lc_b.button("Suggest from blanks", icon=":material/auto_fix_high:"):
                    sugg = suggest_loqs_from_blanks(batch, proc)
                    if sugg:
                        st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **sugg}
                        st.session_state["method_editor_nonce"] = (
                            int(st.session_state.get("method_editor_nonce", 0)) + 1
                        )
                        st.session_state["loq_editor_nonce"] = loq_nonce + 1
                        st.session_state["_pending_toast"] = f"Suggested LoQs for {len(sugg)} analyte(s)."
                        st.rerun()
                    else:
                        st.info("Need ≥ 2 calibration blanks (CalBlk) to estimate blank-based LoQs.")
                if lc_c.button(
                    "Set LoQ = lowest std",
                    icon=":material/vertical_align_bottom:",
                    key="btn_tab5_loq_lowest_std",
                    help=FIELD_HELP["loq_lowest_std"],
                ):
                    low_loqs = suggest_loqs_from_lowest_std(batch)
                    if low_loqs:
                        st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **low_loqs}
                        st.session_state["method_editor_nonce"] = (
                            int(st.session_state.get("method_editor_nonce", 0)) + 1
                        )
                        st.session_state["loq_editor_nonce"] = loq_nonce + 1
                        st.session_state["_pending_toast"] = f"Set lowest-std LoQs for {len(low_loqs)} analyte(s)."
                        st.rerun()
                    else:
                        st.info("No positive calibration standards found to derive LoQs.")

                multiline_map = get_multiline_elements(batch)
                if multiline_map:
                    comp_df = build_line_comparison_df(batch, proc)
                    has_interf = bool(not comp_df.empty and (comp_df["Status"] == "INTERFERENCE?").any())
                    with st.expander(
                        f"Multi-Isotope / Multi-Wavelength Interference Comparison ({len(multiline_map)} element(s))",
                        expanded=has_interf,
                        icon=":material/compare_arrows:",
                    ):
                        st.caption(FIELD_HELP["multiline_comparison"])
                        if not comp_df.empty:
                            st.dataframe(comp_df, width="stretch", hide_index=True)
                        ml_elems = list(multiline_map.keys())
                        sel_ml_elem = st.selectbox(
                            "Plot comparison for element", options=ml_elems, key="tab5_multiline_plot_elem"
                        )
                        if sel_ml_elem is not None:
                            st.plotly_chart(
                                build_line_comparison_figure(batch, sel_ml_elem, streamlit_theme=True),
                                width="stretch",
                            )
                        st.markdown("**Choose preferred reporting line per element**")
                        pref_cols = st.columns(min(len(ml_elems), 4))
                        chosen_prefs: Dict[str, str] = {}
                        active_rep = set(st.session_state["report_analytes"])
                        for idx_e, elem in enumerate(ml_elems):
                            opts_e = multiline_map[elem]
                            cur_pref = next((ln for ln in opts_e if ln in active_rep), opts_e[0])
                            picked_ln = pref_cols[idx_e % len(pref_cols)].selectbox(
                                f"{elem} line",
                                options=opts_e,
                                index=opts_e.index(cur_pref) if cur_pref in opts_e else 0,
                                key=f"tab5_pref_line_{elem}",
                            )
                            if picked_ln is not None:
                                chosen_prefs[elem] = picked_ln
                        if st.button(
                            "Apply preferred lines to report",
                            key="btn_apply_preferred_lines",
                            type="primary",
                            icon=":material/check:",
                        ):
                            st.session_state["report_analytes"] = apply_preferred_lines(batch, chosen_prefs)
                            st.session_state.pop("tab5_report_analytes", None)
                            st.session_state["_pending_toast"] = (
                                f"Applied preferred reporting lines for {len(chosen_prefs)} element(s)."
                            )
                            st.rerun()

                st.subheader("Client report preview")
                preview_df = build_client_preview_df(
                    batch,
                    proc,
                    instrument_loqs=st.session_state["instrument_loqs"],
                    unit=st.session_state["unit"],
                    analytes=st.session_state["report_analytes"] or None,
                    prep_groups=st.session_state["report_prep_groups"] or None,
                    report_mode=st.session_state["report_mode"],
                    high_analytes=st.session_state["high_analytes"],
                    low_analytes=st.session_state["low_analytes"],
                    high_units=str(st.session_state["high_units"]),
                    low_units=str(st.session_state["low_units"]),
                    exclude_washes=bool(st.session_state["exclude_washes"]),
                )
                if preview_df.empty:
                    st.info("No active unknown client samples to preview.")
                else:
                    st.dataframe(preview_df, width="stretch", hide_index=True)
            _render_step_nav(5)

    # === TAB 6: EXPORT & PROFILE ===
    if tab_export.open:
        with tab_export:
            if batch is None or proc is None:
                st.warning("Load and calibrate a batch first.")
            else:
                ec1, ec2 = st.columns([1.4, 1.0])
                title_in = ec1.text_input("Report title", value=str(st.session_state["report_title"]))
                if title_in != st.session_state["report_title"]:
                    st.session_state["report_title"] = title_in
                inc_qc = ec2.checkbox("Include QA/QC sheet in Excel", value=bool(st.session_state["include_qc_sheet"]))
                if inc_qc != st.session_state["include_qc_sheet"]:
                    st.session_state["include_qc_sheet"] = inc_qc
                notes_in = st.text_area(
                    "Analyst audit notes",
                    value=str(st.session_state["notes"]),
                    help=FIELD_HELP["audit_notes"],
                )
                if notes_in != st.session_state["notes"]:
                    st.session_state["notes"] = notes_in

                effective_cal_concs = extract_calibration_concentrations_from_batch(batch)
                recipe = _build_current_recipe(batch.name, effective_cal_concs=effective_cal_concs)
                recipe_toml = recipe.to_toml()
                cache_key = hashlib.sha256(recipe_toml.encode("utf-8") + st.session_state["counts_bytes"]).hexdigest()[
                    :16
                ]

                st.subheader("ISO/IEC 17025 pre-export checklist")
                checklist = build_export_readiness_summary(batch, proc, recipe, alerts, qc_df, active_profile)
                st.dataframe(pd.DataFrame(checklist), width="stretch", hide_index=True)

                offline_html = st.checkbox(
                    "Embed Plotly JS for offline HTML report",
                    value=False,
                    help=FIELD_HELP["offline_html"],
                )

                xlsx_name, xlsx_bytes = _cached_export_excel(cache_key, batch, recipe)
                html_name, html_bytes = _cached_export_html(
                    f"{cache_key}:{offline_html}:{st.session_state['lab_name']}",
                    batch,
                    proc,
                    recipe,
                    str(st.session_state["lab_name"]),
                    offline_html,
                )
                script_text = export_script_text(
                    recipe,
                    counts_name=str(st.session_state["counts_name"]),
                    cal_name=st.session_state["cal_name"],
                    prep_name=st.session_state["prep_name"],
                    output_name=xlsx_name,
                )

                with st.expander("Save as reusable LabProfile (.toml)", expanded=False, icon=":material/badge:"):
                    st.caption(FIELD_HELP["lab_profile_export"])
                    pc1, pc2 = st.columns(2)
                    prof_short_in = pc1.text_input(
                        "Lab short name",
                        value=str(st.session_state.get("lab_short_name", "")),
                        key="tab6_prof_short_name",
                    )
                    if prof_short_in != st.session_state.get("lab_short_name", ""):
                        st.session_state["lab_short_name"] = prof_short_in
                    inc_istd_p = pc1.checkbox("Include ISTD map", value=True, key="p_inc_istd")
                    key_elem_p = pc1.checkbox("Key ISTDs by element symbol", value=True, key="p_key_elem")
                    inc_wt_p = pc1.checkbox("Include per-analyte weightings", value=True, key="p_inc_wt")
                    inc_loq_p = pc2.checkbox("Include instrumental LoQs", value=True, key="p_inc_loq")
                    inc_cal_p = pc2.checkbox("Include calibration table / mix", value=True, key="p_inc_cal")
                    key_cal_elem_p = pc2.checkbox(
                        "Key calibration table by element symbol", value=True, key="p_key_cal"
                    )
                    inc_grp_p = pc2.checkbox("Include high/low analyte groups", value=True, key="p_inc_grp")

                    exp_mix_name = st.session_state.get("standard_mix_name") or (
                        active_profile.calibration_mix_name if active_profile is not None else None
                    )
                    exp_mix_mode: Literal["nominal", "dilution"] = (
                        "dilution"
                        if (
                            st.session_state.get("standard_mix_name")
                            and st.session_state.get("standard_mix_mode") == "dilution"
                        )
                        or (
                            not st.session_state.get("standard_mix_name")
                            and active_profile is not None
                            and active_profile.calibration_mix_mode == "dilution"
                        )
                        else "nominal"
                    )
                    exp_mix_levels = st.session_state.get("standard_mix_levels") or (
                        active_profile.calibration_mix_levels if active_profile is not None else None
                    )

                    export_profile = LabProfile.from_batch(
                        batch,
                        proc,
                        name=str(st.session_state["lab_name"]).strip() or "My ICP Laboratory",
                        short_name=str(st.session_state.get("lab_short_name", "")).strip() or None,
                        instrument_loqs=st.session_state["instrument_loqs"],
                        qc_limits=st.session_state["qc_limits"],
                        standard_mixes=active_profile.standard_mixes if active_profile is not None else None,
                        standard_mix_name=exp_mix_name,
                        standard_mix_mode=exp_mix_mode,
                        standard_mix_levels=exp_mix_levels,
                        high_analytes=st.session_state["high_analytes"],
                        low_analytes=st.session_state["low_analytes"],
                        high_units=str(st.session_state["high_units"]),
                        low_units=str(st.session_state["low_units"]),
                        include_istd=inc_istd_p,
                        key_istd_by_element=key_elem_p,
                        key_calibration_by_element=key_cal_elem_p,
                        include_analyte_weightings=inc_wt_p,
                        include_loqs=inc_loq_p,
                        include_calibration_table=inc_cal_p,
                        include_analyte_groups=inc_grp_p,
                    )
                    export_profile_toml = export_profile.to_toml()
                    prof_fname = (
                        f"{(export_profile.short_name or export_profile.name).replace(' ', '_').lower()}"
                        "_lab_profile.toml"
                    )
                    st.code(export_profile_toml, language="toml")

                st.subheader("Downloads")
                d1, d2, d3, d4, d5 = st.columns(5)
                d1.download_button(
                    "Excel Formula Report",
                    data=xlsx_bytes,
                    file_name=xlsx_name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    icon=":material/table_view:",
                    width="stretch",
                )
                d2.download_button(
                    "Interactive HTML Report",
                    data=html_bytes,
                    file_name=html_name,
                    mime="text/html",
                    icon=":material/web:",
                    width="stretch",
                )
                d3.download_button(
                    "RunRecipe (.toml)",
                    data=recipe_toml.encode("utf-8"),
                    file_name=f"{(batch.name or 'run').replace(' ', '_')}_recipe.toml",
                    mime="text/plain",
                    icon=":material/description:",
                    width="stretch",
                )
                d4.download_button(
                    "process_run.py",
                    data=script_text.encode("utf-8"),
                    file_name="process_run.py",
                    mime="text/x-python",
                    icon=":material/code:",
                    width="stretch",
                )
                d5.download_button(
                    "LabProfile (.toml)",
                    data=export_profile_toml.encode("utf-8"),
                    file_name=prof_fname,
                    mime="text/plain",
                    icon=":material/badge:",
                    width="stretch",
                    help=FIELD_HELP["lab_profile_export"],
                )

                with st.expander("Preview RunRecipe.toml", expanded=True, icon=":material/code:"):
                    st.code(recipe_toml, language="toml")
            _render_step_nav(6)


main()
