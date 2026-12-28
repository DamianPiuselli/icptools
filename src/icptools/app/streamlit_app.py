"""
Interactive ICP-MS / ICP-OES Analyst Workbench built on icptools + Streamlit.
Runs both locally (`icptools-app`) and 100% client-side in stlite WebAssembly.
"""

import hashlib
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from icptools.app.demos import DemoKey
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
    WORKFLOW_STEPS,
)
from icptools.app.state import (
    TAB_LABELS,
    apply_recipe_to_state,
    build_current_recipe,
    cached_base_batch,
    cached_demo,
    cached_processed_run,
    cached_starter_generic,
    cached_starter_prep,
    clear_file_specific_overrides,
    init_defaults,
)
from icptools.app.tabs import (
    render_tab_calibration,
    render_tab_curves,
    render_tab_export,
    render_tab_import,
    render_tab_qc,
    render_tab_results,
    render_tab_samples,
)
from icptools.diagnostics import DiagnosticAlert
from icptools.parsers.generic import detect_delimiter, detect_header_row
from icptools.profiles.profile import LabProfile, QCLimits
from icptools.profiles.recipe import RunRecipe
from icptools.profiles.standards_mixes import BUILTIN_STANDARD_MIXES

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


def _load_demo(demo_key: DemoKey) -> None:
    bundle = cached_demo(demo_key)
    st.session_state["counts_bytes"] = bundle.counts_bytes
    st.session_state["counts_name"] = bundle.counts_name
    st.session_state["cal_bytes"] = bundle.cal_bytes
    st.session_state["cal_name"] = bundle.cal_name
    st.session_state["prep_bytes"] = bundle.prep_bytes
    st.session_state["prep_name"] = bundle.prep_name
    apply_recipe_to_state(bundle.recipe)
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
    apply_recipe_to_state(RunRecipe())
    st.session_state["_pending_toast"] = "Returned to workbench home."
    st.rerun()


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
                clear_file_specific_overrides()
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
                    apply_recipe_to_state(rec)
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
            clear_file_specific_overrides()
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
            data=cached_starter_prep(),
            file_name="icptools_sample_prep_template.csv",
            mime="text/csv",
            icon=":material/download:",
        )
        c2.download_button(
            "Download generic ICP-MS CSV template",
            data=cached_starter_generic(),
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
    init_defaults()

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

        base_batch = cached_base_batch(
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
        recipe_preview = build_current_recipe(base_batch.name)
        has_manual_cal = bool(st.session_state["calibration_concentrations"])
        prof_sig = str(st.session_state.get("_loaded_profile_sig") or "")
        run_key = hashlib.sha256(
            f"{base_key}|{prof_sig}|{cal_bytes is not None}|{has_manual_cal}|{recipe_preview.to_toml()}".encode("utf-8")
        ).hexdigest()[:20]

        batch, proc, alerts, qc_df, profile_cal_matches = cached_processed_run(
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

    if tab_import.open:
        with tab_import:
            render_tab_import(batch, load_error)
    if tab_samples.open:
        with tab_samples:
            render_tab_samples(batch, base_batch, qc_limits)
    if tab_cal_setup.open:
        with tab_cal_setup:
            render_tab_calibration(batch, proc, active_profile, profile_cal_matches)
    if tab_curves.open:
        with tab_curves:
            render_tab_curves(batch, proc, qc_limits)
    if tab_qc.open:
        with tab_qc:
            render_tab_qc(batch, qc_df, alerts, qc_limits)
    if tab_results.open:
        with tab_results:
            render_tab_results(batch, proc)
    if tab_export.open:
        with tab_export:
            render_tab_export(batch, proc, alerts, qc_df, active_profile)


main()
