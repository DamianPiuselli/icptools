"""Streamlit AppTest smoke verification for the icptools ICP-MS / ICP-OES Workbench."""

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = st_testing.AppTest

APP_PATH = str(Path(__file__).resolve().parents[1] / "src" / "icptools" / "app" / "streamlit_app.py")

TAB_LABELS = [
    ":material/tune: 0. Import",
    ":material/checklist: 1. Samples & prep",
    ":material/grid_on: 2. Calibration setup",
    ":material/straighten: 3. Curves & fit",
    ":material/verified: 4. QA/QC & diagnostics",
    ":material/table_view: 5. Results & dilutions",
    ":material/download: 6. Export & profile",
]


def test_landing_page_renders_cleanly() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    assert len(at.title) == 1
    assert "icptools" in at.title[0].value
    button_keys = {b.key for b in at.button if b.key}
    assert {"hero_demo_water", "hero_demo_soil", "hero_demo_mixed"} <= button_keys
    assert len(at.get("download_button")) >= 2


def test_guided_step_navigation_and_reset_home() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_water").click().run()
    assert not at.exception

    at.button(key="nav_next_0").click().run()
    assert not at.exception
    assert at.session_state["active_tab"] == TAB_LABELS[1]

    at.button(key="nav_prev_1").click().run()
    assert not at.exception
    assert at.session_state["active_tab"] == TAB_LABELS[0]

    at.button(key="sidebar_reset_home").click().run()
    assert not at.exception
    assert at.session_state["counts_bytes"] is None


@pytest.mark.slow
@pytest.mark.parametrize("demo_btn", ["hero_demo_water", "hero_demo_soil", "hero_demo_mixed"])
def test_demos_and_all_dynamic_tabs_execute_cleanly(demo_btn: str) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key=demo_btn).click().run()
    assert not at.exception
    assert len(at.tabs) == 7

    for lbl in TAB_LABELS:
        at.session_state["active_tab"] = lbl
        at.run()
        assert not at.exception


@pytest.mark.slow
def test_tab2_calibration_setup_and_tab6_exports() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_water").click().run()
    assert not at.exception

    # Tab 2: Calibration setup renders matrix editor, method editor, and LabProfile export
    at.session_state["active_tab"] = TAB_LABELS[2]
    at.run()
    assert not at.exception
    btn_keys = {b.key for b in at.button if b.key}
    assert {"btn_apply_cal_matrix", "btn_apply_method_table", "btn_fill_mix_matrix", "btn_tab2_auto_istd"} <= btn_keys
    at.button(key="btn_tab2_auto_istd").click().run()
    assert not at.exception
    assert len(at.get("download_button")) >= 1

    # Tab 6: Export & profile renders 5 downloads and RunRecipe includes calibration concentrations
    at.session_state["active_tab"] = TAB_LABELS[6]
    at.run()
    assert not at.exception
    assert len(at.code) >= 2
    recipe_blocks = [c.value for c in at.code if 'mode = "split_dilution"' in c.value]
    assert len(recipe_blocks) == 1
    assert "[calibration.concentrations." in recipe_blocks[0]
    assert len(at.get("download_button")) == 5


@pytest.mark.slow
def test_tab0_generic_column_mapping_editor_renders() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_mixed").click().run()
    assert not at.exception
    btn_keys = {b.key for b in at.button if b.key}
    assert {"btn_apply_col_map", "btn_reset_col_map"} <= btn_keys


@pytest.mark.slow
def test_tab3_istd_none_option_and_tab5_loq_nonce_sync() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_soil").click().run()
    assert not at.exception

    # Tab 3: Internal standard selectbox includes "(None)"
    at.session_state["active_tab"] = TAB_LABELS[3]
    at.run()
    assert not at.exception
    is_boxes = [sb for sb in at.selectbox if sb.label.startswith("Internal standard for ")]
    assert is_boxes and "(None)" in is_boxes[0].options

    # Tab 5: LoQ editor uses dynamic nonce key and syncs cleanly
    at.session_state["active_tab"] = TAB_LABELS[5]
    at.run()
    assert not at.exception
    assert int(at.session_state["loq_editor_nonce"]) >= 1


@pytest.mark.slow
def test_p1_workbench_controls_bulk_prep_qc_targets_and_lowest_loq() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_soil").click().run()
    assert not at.exception

    # Tab 1: Bulk prep & auto-exclude washes buttons render
    at.session_state["active_tab"] = TAB_LABELS[1]
    at.run()
    assert not at.exception
    t1_keys = {b.key for b in at.button if b.key}
    assert {"btn_apply_bulk_prep", "btn_auto_exclude_washes"} <= t1_keys

    # Tab 2: Merge write mode & Set LoQ = lowest std button
    at.session_state["active_tab"] = TAB_LABELS[2]
    at.run()
    assert not at.exception
    assert "btn_tab2_loq_lowest_std" in {b.key for b in at.button if b.key}
    at.button(key="btn_tab2_loq_lowest_std").click().run()
    assert not at.exception
    assert at.session_state["instrument_loqs"]["Cr52"] == pytest.approx(0.5)

    # Tab 4: QC targets editor & Fill QC rows from standard button
    at.session_state["active_tab"] = TAB_LABELS[4]
    at.run()
    assert not at.exception
    t4_keys = {b.key for b in at.button if b.key}
    assert {"btn_fill_qc_from_std", "btn_apply_qc_targets"} <= t4_keys
    at.button(key="btn_fill_qc_from_std").click().run()
    assert not at.exception

    # Tab 5: Output scope + Set LoQ = lowest std button
    at.session_state["active_tab"] = TAB_LABELS[5]
    at.run()
    assert not at.exception
    assert "btn_tab5_loq_lowest_std" in {b.key for b in at.button if b.key}
