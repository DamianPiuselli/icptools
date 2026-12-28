"""Shared headless LibreOffice evaluation helper with isolated user profile."""

import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest


def evaluate_workbook_with_libreoffice(xlsx_path: Path) -> openpyxl.Workbook:
    """Evaluates Excel formulas via headless LibreOffice using an isolated temp profile."""
    if not shutil.which("libreoffice"):
        pytest.skip("libreoffice not available for headless formula evaluation")

    td = xlsx_path.parent / f"eval_{xlsx_path.stem}"
    td.mkdir(parents=True, exist_ok=True)
    lo_profile = td / "lo_profile"
    lo_profile.mkdir(parents=True, exist_ok=True)
    user_inst = f"-env:UserInstallation={lo_profile.resolve().as_uri()}"
    ods_path = td / f"{xlsx_path.stem}.ods"

    subprocess.run(
        ["libreoffice", user_inst, "--headless", "--convert-to", "ods", "--outdir", str(td), str(xlsx_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["libreoffice", user_inst, "--headless", "--convert-to", "xlsx", str(ods_path), "--outdir", str(td)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return openpyxl.load_workbook(td / xlsx_path.name, data_only=True)
