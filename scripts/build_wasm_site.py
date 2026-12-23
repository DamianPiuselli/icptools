"""Builds the static stlite (Pyodide WebAssembly) bundle for GitHub Pages deployment."""

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_HTML = REPO_ROOT / "web" / "index.html"
STREAMLIT_APP = REPO_ROOT / "src" / "icptools" / "app" / "streamlit_app.py"
STREAMLIT_CONFIG = REPO_ROOT / ".streamlit" / "config.toml"


def build_site(
    output_dir: Path,
    wheel_dir: Path,
    skip_build: bool = False,
) -> Path:
    """Builds the icptools wheel and assembles the static stlite WASM site directory."""
    wheel_dir.mkdir(parents=True, exist_ok=True)
    if not skip_build:
        for old_whl in wheel_dir.glob("icptools-*.whl"):
            old_whl.unlink()
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(wheel_dir)],
            cwd=str(REPO_ROOT),
            check=True,
        )

    wheels = sorted(wheel_dir.glob("icptools-*.whl"))
    if not wheels:
        raise FileNotFoundError(f"No icptools-*.whl found in '{wheel_dir}'.")
    wheel_path = wheels[-1]

    if output_dir.exists():
        shutil.rmtree(output_dir)
    wheels_out = output_dir / "wheels"
    wheels_out.mkdir(parents=True, exist_ok=True)

    shutil.copy2(wheel_path, wheels_out / wheel_path.name)
    shutil.copy2(STREAMLIT_APP, output_dir / "streamlit_app.py")
    if STREAMLIT_CONFIG.exists():
        streamlit_dir = output_dir / ".streamlit"
        streamlit_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STREAMLIT_CONFIG, streamlit_dir / "config.toml")

    hasher = hashlib.sha256()
    for src in (STREAMLIT_APP, STREAMLIT_CONFIG, wheel_path):
        if src.exists():
            hasher.update(src.read_bytes())
    build_id = hasher.hexdigest()[:12]

    html_content = (
        TEMPLATE_HTML.read_text(encoding="utf-8")
        .replace("__ICPTOOLS_WHEEL__", wheel_path.name)
        .replace("__BUILD_ID__", build_id)
    )
    (output_dir / "index.html").write_text(html_content, encoding="utf-8")
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")
    return output_dir


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Build static stlite WASM site for icptools.")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "_site")
    parser.add_argument("--wheel-dir", type=Path, default=REPO_ROOT / "dist")
    parser.add_argument("--skip-build", action="store_true", help="Reuse an existing wheel in --wheel-dir.")
    args = parser.parse_args(argv)

    out = build_site(output_dir=args.output_dir, wheel_dir=args.wheel_dir, skip_build=args.skip_build)
    print(f"Built stlite WASM site in {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
