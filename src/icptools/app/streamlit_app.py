"""
Interactive ICP-MS / ICP-OES Analyst Workbench built on icptools + Streamlit.
Runs both locally (`icptools-app`) and 100% client-side in stlite WebAssembly.
"""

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
    build_calibration_points_df,
    build_client_preview_df,
    build_demo_dataset,
    build_samples_editor_df,
    evaluate_calibration_cue,
    evaluate_istd_cue,
    evaluate_overrange_cue,
    export_html_bytes,
    export_script_text,
    export_workbook_bytes,
    extract_sample_overrides_from_df,
    load_batch_from_bytes,
    suggest_loqs_from_blanks,
)
from icptools.calibration import VALID_WEIGHTINGS
from icptools.diagnostics import diagnostics_to_dataframe, run_diagnostics
from icptools.models import SampleMatrix, SampleType
from icptools.parsers.generic import detect_delimiter, detect_header_row, list_excel_sheets, read_raw_table
from icptools.profiles.profile import LabProfile, QCLimits
from icptools.profiles.recipe import RunRecipe, SampleOverride
from icptools.profiles.standards_mixes import BUILTIN_STANDARD_MIXES
from icptools.qc import get_qc_summary
from icptools.reporting import get_calibration_summary
from icptools.reporting_html import (
    build_calibration_figure,
    build_istd_stability_figure,
    build_qc_summary_figure,
)

TAB_LABELS: List[str] = [
    ":material/tune: 0. Method & import",
    ":material/checklist: 1. Samples, prep & triage",
    ":material/straighten: 2. Calibration & ISTD",
    ":material/verified: 3. QA/QC & diagnostics",
    ":material/table_view: 4. Results, LoQ & dilutions",
    ":material/download: 5. Export & recipe",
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
        st.session_state["default_weighting"] = "blank_offset"
        st.session_state["analyte_weightings"] = {}
        st.session_state["analyte_to_is"] = {}
        st.session_state["excluded_samples"] = []
        st.session_state["excluded_cal_points"] = {}
        st.session_state["sample_overrides"] = []
        st.session_state["standard_mix_name"] = None
        st.session_state["standard_mix_levels"] = {}
        st.session_state["instrument_loqs"] = {}
        st.session_state["report_mode"] = "standard"
        st.session_state["unit"] = None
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
        st.session_state["active_profile"] = None
        st.session_state["uploader_nonce"] = 0


def _apply_recipe_to_state(recipe: RunRecipe) -> None:
    st.session_state["parser_mode"] = recipe.parser_mode
    st.session_state["counts_sheet"] = recipe.counts_sheet
    st.session_state["cal_sheet"] = recipe.cal_sheet
    st.session_state["header_row"] = int(recipe.header_row)
    st.session_state["delimiter"] = recipe.delimiter
    st.session_state["decimal"] = recipe.decimal
    st.session_state["default_weighting"] = recipe.default_weighting
    st.session_state["analyte_weightings"] = dict(recipe.analyte_weightings)
    st.session_state["analyte_to_is"] = dict(recipe.analyte_to_is)
    st.session_state["excluded_samples"] = list(recipe.excluded_samples)
    st.session_state["excluded_cal_points"] = {k: list(v) for k, v in recipe.excluded_cal_points.items()}
    st.session_state["sample_overrides"] = list(recipe.sample_overrides)
    st.session_state["standard_mix_name"] = recipe.standard_mix_name
    st.session_state["standard_mix_levels"] = dict(recipe.standard_mix_levels)
    st.session_state["instrument_loqs"] = dict(recipe.instrument_loqs)
    st.session_state["report_mode"] = recipe.report_mode
    st.session_state["unit"] = recipe.unit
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


def _build_current_recipe(batch_name: str) -> RunRecipe:
    return RunRecipe(
        batch_name=batch_name,
        parser_mode=st.session_state["parser_mode"],
        counts_sheet=st.session_state["counts_sheet"],
        cal_sheet=st.session_state["cal_sheet"],
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=str(st.session_state["decimal"]),
        report_title=str(st.session_state["report_title"]),
        notes=str(st.session_state["notes"]),
        excluded_samples=list(st.session_state["excluded_samples"]),
        excluded_cal_points={k: list(v) for k, v in st.session_state["excluded_cal_points"].items()},
        default_weighting=str(st.session_state["default_weighting"]),
        analyte_weightings=dict(st.session_state["analyte_weightings"]),
        analyte_to_is=dict(st.session_state["analyte_to_is"]),
        standard_mix_name=st.session_state["standard_mix_name"],
        standard_mix_levels=dict(st.session_state["standard_mix_levels"]),
        instrument_loqs=dict(st.session_state["instrument_loqs"]),
        report_mode=st.session_state["report_mode"],
        unit=st.session_state["unit"],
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
            st.session_state["prep_bytes"] = up_prep.getvalue()
            st.session_state["prep_name"] = up_prep.name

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
                try:
                    prof = LabProfile.from_toml_text(up_profile.getvalue().decode("utf-8"), source_name=up_profile.name)
                    st.session_state["active_profile"] = prof
                    st.session_state["lab_name"] = prof.name
                    st.session_state["default_weighting"] = prof.default_weighting
                    st.session_state["qc_limits"] = prof.qc_limits
                    if prof.default_loqs:
                        st.session_state["instrument_loqs"] = {
                            **prof.default_loqs,
                            **st.session_state["instrument_loqs"],
                        }
                    st.success(f"Loaded profile: {prof.name}")
                except Exception as exc:
                    st.error(f"Invalid LabProfile TOML: {exc}")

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
    for row_start in (0, 3):
        cols = st.columns(3, gap="small")
        for col, step in zip(cols, WORKFLOW_STEPS[row_start : row_start + 3], strict=True):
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
    custom_mixes = active_profile.standard_mixes if active_profile is not None else None

    batch = None
    proc = None
    load_error: Optional[str] = None
    try:
        batch = load_batch_from_bytes(
            st.session_state["counts_bytes"],
            st.session_state["counts_name"],
            parser_mode=st.session_state["parser_mode"],
            counts_sheet=st.session_state["counts_sheet"],
            header_row=int(st.session_state["header_row"]),
            delimiter=st.session_state["delimiter"],
            decimal=str(st.session_state["decimal"]),
            cal_bytes=st.session_state["cal_bytes"],
            cal_sheet=st.session_state["cal_sheet"],
            prep_bytes=st.session_state["prep_bytes"],
            prep_name=st.session_state["prep_name"],
        )
        if active_profile is not None:
            active_profile.apply_istd_preferences(batch)
        recipe_preview = _build_current_recipe(batch.name)
        proc = recipe_preview.apply_to_batch(batch, process=True, custom_mixes=custom_mixes)
    except Exception as exc:
        load_error = str(exc)

    qc_limits: QCLimits = st.session_state["qc_limits"]
    alerts = (
        run_diagnostics(
            batch,
            proc,
            is_limits=qc_limits.is_recovery,
            max_rsd_pct=qc_limits.max_rsd_pct,
            min_r2=qc_limits.min_r2,
            max_cal_re_pct=qc_limits.max_cal_re_pct,
            max_low_std_re_pct=qc_limits.max_low_std_re_pct,
            instrument_loqs=st.session_state["instrument_loqs"] or None,
        )
        if batch is not None and proc is not None
        else []
    )
    qc_df = (
        get_qc_summary(
            batch,
            is_limits=qc_limits.is_recovery,
            ccv_limits=qc_limits.ccv,
            crm_limits=qc_limits.crm,
            spike_limits=qc_limits.spike,
            dup_rpd_max=qc_limits.dup_rpd_max,
        )
        if batch is not None
        else pd.DataFrame()
    )

    _render_context_bar(batch, proc, qc_df, len(alerts), active_profile)

    tabs = st.tabs(TAB_LABELS, key="active_tab", on_change="rerun")
    tab_import, tab_samples, tab_cal, tab_qc, tab_results, tab_export = tabs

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
                        "Decimal separator", options=[".", ","], index=0 if st.session_state["decimal"] == "." else 1
                    )
                    if (
                        sel_d is not None
                        and sel_dec is not None
                        and (sel_d != st.session_state["delimiter"] or sel_dec != st.session_state["decimal"])
                    ):
                        st.session_state["delimiter"] = sel_d
                        st.session_state["decimal"] = sel_dec
                        st.rerun()

            if batch is not None:
                with st.expander("Detected analytes & ISTD mapping", expanded=True, icon=":material/science:"):
                    an_rows = [
                        {
                            "Analyte": a.name,
                            "Element": a.element,
                            "Mass": a.mass,
                            "Gas Mode": a.gas_mode or "—",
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
                editor_df = build_samples_editor_df(batch)
                edited = st.data_editor(
                    editor_df,
                    hide_index=True,
                    width="stretch",
                    key="samples_data_editor",
                    column_config={
                        "Excluded": st.column_config.CheckboxColumn("Excluded"),
                        "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                        "Type": st.column_config.SelectboxColumn("Type", options=[t.value for t in SampleType]),
                        "Matrix": st.column_config.SelectboxColumn("Matrix", options=[m.value for m in SampleMatrix]),
                        "Mass (g)": st.column_config.NumberColumn("Mass (g)", min_value=0.0001, format="%.4f"),
                        "% Humidity": st.column_config.NumberColumn(
                            "% Humidity", min_value=0.0, max_value=99.9, format="%.1f"
                        ),
                        "Vol (mL)": st.column_config.NumberColumn("Vol (mL)", min_value=0.1, format="%.1f"),
                        "DF": st.column_config.NumberColumn("DF", min_value=0.01, format="%.2f"),
                    },
                )
                b1, b2, _ = st.columns([1.2, 1.2, 3.0])
                if b1.button("Apply sample edits", type="primary", icon=":material/save:"):
                    excl_ids, overrides = extract_sample_overrides_from_df(batch, edited)
                    st.session_state["excluded_samples"] = excl_ids
                    st.session_state["sample_overrides"] = overrides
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
                            matrix=ov.matrix,
                            prep_group=ov.prep_group,
                            mass=ov.mass,
                            percent_humidity=ov.percent_humidity,
                            final_volume=ov.final_volume,
                            dilution_factor=ov.dilution_factor,
                            parent_sample_id=ov.parent_sample_id,
                        )
                        for ov in st.session_state["sample_overrides"]
                    ]
                    st.rerun()

                st.subheader("Internal standard recovery across sequence")
                st.plotly_chart(
                    build_istd_stability_figure(batch, is_limits=qc_limits.is_recovery),
                    width="stretch",
                )
            _render_step_nav(1)

    # === TAB 2: CALIBRATION & ISTD ===
    if tab_cal.open:
        with tab_cal:
            if batch is None or proc is None:
                st.warning("Load a valid counts file in Tab 0 first.")
            else:
                _render_cue(
                    evaluate_calibration_cue(proc, min_r2=qc_limits.min_r2, max_re_pct=qc_limits.max_cal_re_pct)
                )

                with st.container(border=True):
                    st.subheader("Regression model & weighting")
                    wt_opts = list(VALID_WEIGHTINGS)
                    cur_wt = st.session_state["default_weighting"]
                    sel_wt = st.selectbox(
                        "Default weighting",
                        options=wt_opts,
                        index=wt_opts.index(cur_wt) if cur_wt in wt_opts else 1,
                        help=FIELD_HELP["default_weighting"],
                    )
                    if sel_wt is not None:
                        st.caption(WEIGHTING_DESCRIPTIONS.get(sel_wt, ""))
                        if sel_wt != st.session_state["default_weighting"]:
                            st.session_state["default_weighting"] = sel_wt
                            st.rerun()

                    mix_opts = ["(None)"] + list(BUILTIN_STANDARD_MIXES.keys())
                    cur_mix = st.session_state["standard_mix_name"] or "(None)"
                    picked_mix = st.selectbox(
                        "Optional StandardMix preset",
                        options=mix_opts,
                        index=mix_opts.index(cur_mix) if cur_mix in mix_opts else 0,
                        help=FIELD_HELP["standard_mix"],
                    )
                    if picked_mix is not None and picked_mix != cur_mix:
                        st.session_state["standard_mix_name"] = None if picked_mix == "(None)" else picked_mix
                        st.rerun()

                cal_df = get_calibration_summary(proc)
                if not cal_df.empty:
                    st.subheader("Calibration summary")
                    st.dataframe(cal_df, width="stretch", hide_index=True)

                quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
                istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
                if quant_analytes:
                    sel_an = st.selectbox("Inspect analyte curve & points", options=quant_analytes, index=0)
                    if sel_an is not None:
                        c_l, c_r = st.columns([1.2, 1.0])
                        with c_l:
                            st.plotly_chart(
                                build_calibration_figure(proc, sel_an, max_re_pct=qc_limits.max_cal_re_pct),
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
                            if istd_names:
                                cur_is = batch.analyte_to_is.get(sel_an, istd_names[0])
                                new_is = st.selectbox(
                                    f"Internal standard for {sel_an}",
                                    options=istd_names,
                                    index=istd_names.index(cur_is) if cur_is in istd_names else 0,
                                )
                            else:
                                new_is = None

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
                                    is_map[sel_an] = new_is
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
            _render_step_nav(2)

    # === TAB 3: QA/QC & DIAGNOSTICS ===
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

                k1, k2, k3 = st.columns(3)
                n_qc_tot = len(qc_df)
                n_qc_pass = int((qc_df["Status"] == "PASS").sum()) if not qc_df.empty else 0
                k1.metric("QA/QC Evaluations", n_qc_tot)
                k2.metric("Pass Rate", f"{(n_qc_pass / n_qc_tot) * 100:.1f}%" if n_qc_tot else "N/A")
                k3.metric("Diagnostic Alerts", len(alerts))

                if not qc_df.empty:
                    st.plotly_chart(build_qc_summary_figure(qc_df), width="stretch")
                    st.subheader("QA/QC table")
                    st.dataframe(qc_df, width="stretch", hide_index=True)

                st.subheader("Diagnostic alerts")
                alerts_df = diagnostics_to_dataframe(alerts)
                if alerts_df.empty:
                    st.success("Zero diagnostic alerts raised.", icon=":material/check_circle:")
                else:
                    st.dataframe(alerts_df, width="stretch", hide_index=True)
            _render_step_nav(3)

    # === TAB 4: RESULTS, LoQ & DILUTIONS ===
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
                        u_opts = ["Auto", "ug/L", "mg/L", "mg/kg"]
                        cur_u = st.session_state["unit"] or "Auto"
                        sel_u = st.selectbox(
                            "Output unit", options=u_opts, index=u_opts.index(cur_u) if cur_u in u_opts else 0
                        )
                        new_u = None if sel_u in (None, "Auto") else sel_u
                        if new_u != st.session_state["unit"]:
                            st.session_state["unit"] = new_u
                            st.rerun()

                st.subheader("Instrumental LoQs (ug/L)")
                loq_rows = [
                    {"Analyte": a, "Instrument LoQ (ug/L)": float(st.session_state["instrument_loqs"].get(a, 0.1))}
                    for a in quant_analytes
                ]
                edited_loqs = st.data_editor(
                    pd.DataFrame(loq_rows),
                    hide_index=True,
                    width="stretch",
                    key="loq_editor",
                    column_config={
                        "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                        "Instrument LoQ (ug/L)": st.column_config.NumberColumn(
                            "Instrument LoQ (ug/L)", min_value=0.0, format="%.4f"
                        ),
                    },
                )
                lc_a, lc_b, _ = st.columns([1.1, 1.3, 3.0])
                if lc_a.button("Apply LoQs", type="primary", icon=":material/save:"):
                    st.session_state["instrument_loqs"] = {
                        str(r["Analyte"]): float(r["Instrument LoQ (ug/L)"]) for _, r in edited_loqs.iterrows()
                    }
                    st.rerun()
                if lc_b.button("Suggest from blanks", icon=":material/auto_fix_high:"):
                    sugg = suggest_loqs_from_blanks(batch, proc)
                    if sugg:
                        st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **sugg}
                        st.session_state["_pending_toast"] = f"Suggested LoQs for {len(sugg)} analyte(s)."
                        st.rerun()
                    else:
                        st.info("Need ≥ 2 calibration blanks (CalBlk) to estimate blank-based LoQs.")

                st.subheader("Client report preview")
                preview_df = build_client_preview_df(
                    batch,
                    proc,
                    instrument_loqs=st.session_state["instrument_loqs"],
                    unit=st.session_state["unit"],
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
            _render_step_nav(4)

    # === TAB 5: EXPORT & RECIPE ===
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

                recipe = _build_current_recipe(batch.name)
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

                st.subheader("Downloads")
                d1, d2, d3, d4 = st.columns(4)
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

                with st.expander("Preview RunRecipe.toml", expanded=True, icon=":material/code:"):
                    st.code(recipe_toml, language="toml")
            _render_step_nav(5)


main()
