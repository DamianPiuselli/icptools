"""Tests for the static stlite WASM site builder and packaged wheel assets."""

import zipfile
from pathlib import Path

from scripts.build_wasm_site import build_site


def test_build_wasm_site_and_wheel_assets(tmp_path: Path) -> None:
    out_dir = tmp_path / "_site"
    wheel_dir = tmp_path / "dist"
    built = build_site(output_dir=out_dir, wheel_dir=wheel_dir, skip_build=False)

    assert built == out_dir
    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "__ICPTOOLS_WHEEL__" not in index_html
    assert "__BUILD_ID__" not in index_html
    assert "@stlite/browser@1.13.0" in index_html
    assert (out_dir / ".nojekyll").exists()
    assert (out_dir / "streamlit_app.py").exists()
    assert (out_dir / ".streamlit" / "config.toml").exists()

    wheels = list((out_dir / "wheels").glob("icptools-*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0], "r") as zf:
        names = set(zf.namelist())
    assert "icptools/templates/report.html" in names
    assert "icptools/app/assets/theme.toml" in names
    assert "icptools/utils.py" in names
    assert "icptools/excel_styles.py" in names
    assert "icptools/app/state.py" in names
    assert "icptools/app/demos.py" in names
    assert "icptools/app/tabs/tab_import.py" in names
