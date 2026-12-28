"""Tab 0: Method & Import renderer."""

from typing import Any, List, Literal, Optional

import pandas as pd
import streamlit as st

from ...parsers.generic import infer_generic_column_mapping
from ..guidance import FIELD_HELP
from ..helpers import build_generic_column_roles_df, extract_generic_column_roles_from_df
from ..state import cached_excel_sheets, cached_raw_preview, render_step_nav


def render_tab_import(batch: Any, load_error: Optional[str]) -> None:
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

        sheets = cached_excel_sheets(st.session_state["counts_bytes"], st.session_state["counts_name"])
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
            raw_for_map = cached_raw_preview(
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
                inferred_map = infer_generic_column_mapping(raw_for_map, decimal=str(st.session_state["decimal"]))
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
                    st.session_state["analyte_to_is"] = {}
                    st.session_state["cal_editor_nonce"] = int(st.session_state.get("cal_editor_nonce", 0)) + 1
                    st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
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
                    st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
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
            raw_df = cached_raw_preview(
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

    render_step_nav(0)
