"""CLI entry point (`icptools-app`) to launch the local Streamlit ICP-MS/OES workbench."""

import subprocess
import sys
from pathlib import Path


def main() -> None:
    """Launches the icptools interactive Streamlit workbench locally."""
    try:
        import streamlit  # noqa: F401
    except ImportError:
        print(
            "Streamlit is required for the local workbench. Install the optional extra:\n  pip install 'icptools[app]'",
            file=sys.stderr,
        )
        raise SystemExit(1) from None

    app_path = Path(__file__).with_name("streamlit_app.py")
    user_args = list(sys.argv[1:])
    theme_args: list[str] = []

    has_cwd_config = (Path.cwd() / ".streamlit" / "config.toml").exists()
    has_base_flag = any(a == "--theme.base" or a.startswith("--theme.base=") for a in user_args)
    if not has_cwd_config and not has_base_flag:
        packaged_theme = Path(__file__).parent / "assets" / "theme.toml"
        if packaged_theme.exists():
            theme_args.append(f"--theme.base={packaged_theme}")

    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path), *theme_args, *user_args]
    result = subprocess.run(cmd, check=False)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
