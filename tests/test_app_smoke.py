"""Streamlit AppTest smoke verification for the icptools ICP-MS / ICP-OES Workbench."""

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = st_testing.AppTest

APP_PATH = str(Path(__file__).resolve().parents[1] / "src" / "icptools" / "app" / "streamlit_app.py")

TAB_LABELS = [
    ":material/tune: 0. Method & import",
    ":material/checklist: 1. Samples, prep & triage",
    ":material/straighten: 2. Calibration & ISTD",
    ":material/verified: 3. QA/QC & diagnostics",
    ":material/table_view: 4. Results, LoQ & dilutions",
    ":material/download: 5. Export & recipe",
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
    assert len(at.tabs) == 6

    for lbl in TAB_LABELS:
        at.session_state["active_tab"] = lbl
        at.run()
        assert not at.exception


@pytest.mark.slow
def test_tab5_exports_and_recipe_preview() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_water").click().run()
    assert not at.exception

    at.session_state["active_tab"] = TAB_LABELS[5]
    at.run()
    assert not at.exception
    assert len(at.code) == 1
    assert "report_mode" in at.code[0].value or 'mode = "split_dilution"' in at.code[0].value
    assert len(at.get("download_button")) == 4
