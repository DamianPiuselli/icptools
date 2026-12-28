"""
Command-line interface (CLI) for icptools.
Provides commands to process ICP-MS/OES batches, audit QA/QC, run structured
diagnostics, and generate auditable Excel / HTML reports directly from the terminal.
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional, Tuple, Union

from .app.helpers import resolve_scoped_sample_ids
from .calibration import VALID_WEIGHTINGS
from .diagnostics import diagnostics_to_dataframe, run_diagnostics
from .models import Batch
from .multidilution import export_multidilution_report
from .parsers import (
    apply_calibration_table,
    apply_sample_prep,
    detect_delimiter,
    detect_header_row,
    parse_agilent_counts,
    parse_generic_counts,
)
from .pipeline import Processor
from .profiles.profile import LabProfile, QCLimits
from .profiles.recipe import RunRecipe
from .qc import get_qc_summary
from .reporting import export_excel_formula_report, export_split_dilution_report
from .reporting_html import export_html_report


def _parse_sheet_arg(raw: Optional[str], fallback: Union[int, str] = 0) -> Union[int, str]:
    if raw is None or not raw.strip():
        return fallback
    stripped = raw.strip()
    if stripped.isdigit():
        return int(stripped)
    return stripped


def _parse_csv_list(raw: Optional[str]) -> Optional[List[str]]:
    if raw is None or not raw.strip():
        return None
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items or None


def _add_common_input_args(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument("counts", type=str, help="Path to instrument counts file (.xlsx, .xls, .csv, .tsv)")
    subparser.add_argument("-c", "--cal", type=str, default=None, help="Path to Agilent CAL.xlsx calibration table")
    subparser.add_argument("-p", "--prep", type=str, default=None, help="Path to sample preparation table (.csv/.xlsx)")
    subparser.add_argument(
        "--generic",
        action="store_true",
        help="Force generic CSV/Excel parser (auto-enabled for .csv/.tsv/.txt files)",
    )
    subparser.add_argument("--header-row", type=int, default=None, help="0-based header row for generic parser")
    subparser.add_argument("--delimiter", type=str, default=None, help="Column delimiter for generic CSV/TSV")
    subparser.add_argument(
        "--decimal", type=str, default=".", help="Decimal separator for generic CSV/TSV ('.' or ',')"
    )
    subparser.add_argument(
        "--layout",
        type=str,
        default="auto",
        choices=["auto", "wide", "long"],
        help="Table layout for generic parser (auto, wide, or long)",
    )
    subparser.add_argument("--sheet", type=str, default=None, help="Worksheet name or 0-based index for Excel files")
    subparser.add_argument("--profile", type=str, default=None, help="Path to reusable LabProfile (.toml)")
    subparser.add_argument("--recipe", type=str, default=None, help="Path to reproducible RunRecipe (.toml)")


def _load_and_process(
    args: argparse.Namespace,
    *,
    cli_weighting: Optional[str] = None,
) -> Tuple[Batch, Processor, Optional[LabProfile], Optional[RunRecipe], QCLimits]:
    profile: Optional[LabProfile] = LabProfile.from_toml(args.profile) if args.profile else None
    recipe: Optional[RunRecipe] = RunRecipe.from_toml(args.recipe) if args.recipe else None

    counts_path = Path(args.counts)
    is_text = counts_path.suffix.lower() in (".csv", ".tsv", ".txt")
    use_generic = bool(args.generic or is_text or (recipe is not None and recipe.parser_mode == "generic"))
    sheet = _parse_sheet_arg(args.sheet, fallback=recipe.counts_sheet if recipe is not None else 0)

    if use_generic:
        raw_bytes = counts_path.read_bytes()
        delim = args.delimiter or (recipe.delimiter if recipe is not None else None)
        if delim is None and is_text:
            delim = detect_delimiter(raw_bytes)
        if args.header_row is not None:
            hdr_row = int(args.header_row)
        elif recipe is not None:
            hdr_row = int(recipe.header_row)
        elif is_text:
            hdr_row = detect_header_row(raw_bytes, filename=counts_path.name, delimiter=delim)
        else:
            hdr_row = 0
        dec = args.decimal if args.decimal != "." else (recipe.decimal if recipe is not None else ".")
        batch = parse_generic_counts(
            raw_bytes,
            filename=counts_path.name,
            sheet_name=sheet,
            header_row=hdr_row,
            delimiter=delim,
            decimal=dec,
            layout=args.layout,
            sample_col=recipe.sample_col if recipe is not None else None,
            type_col=recipe.type_col if recipe is not None else None,
            level_col=recipe.level_col if recipe is not None else None,
            dilution_col=recipe.dilution_col if recipe is not None else None,
            comment_col=recipe.comment_col if recipe is not None else None,
            analyte_cols=(list(recipe.analyte_cols) or None) if recipe is not None else None,
            istd_cols=(list(recipe.istd_cols) or None) if recipe is not None else None,
        )
    else:
        batch = parse_agilent_counts(str(counts_path), sheet_name=sheet)

    if args.cal:
        apply_calibration_table(batch, args.cal)

    if args.prep:
        apply_sample_prep(batch, args.prep)

    if profile is not None:
        profile.apply_istd_preferences(batch)
        recipe_wt_keys = set(recipe.analyte_weightings.keys()) if recipe is not None else set()
        for a_name, wt in profile.analyte_weightings.items():
            if a_name in batch.analytes and a_name not in recipe_wt_keys:
                batch.analyte_weightings[a_name] = wt
        has_recipe_cal = bool(recipe is not None and (recipe.calibration_concentrations or recipe.standard_mix_name))
        if not args.cal and not has_recipe_cal and (profile.calibration_table or profile.calibration_mix_name):
            profile.apply_calibration_table(batch, overwrite=False)

    if recipe is not None:
        if cli_weighting is not None:
            recipe.default_weighting = cli_weighting
        proc = recipe.apply_to_batch(
            batch,
            process=True,
            custom_mixes=profile.standard_mixes if profile is not None else None,
        )
    else:
        eff_wt = cli_weighting or (profile.default_weighting if profile is not None else "none")
        proc = Processor(batch, weighting=eff_wt)
        proc.process()

    qc_limits = recipe.qc_limits if recipe is not None else (profile.qc_limits if profile is not None else QCLimits())
    return batch, proc, profile, recipe, qc_limits


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="icptools",
        description="icptools: Analytical processing and Excel formula report engine for ICP-MS and ICP-OES.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Sub-commands")

    # Command: process
    proc_parser = subparsers.add_parser("process", help="Process an analytical batch and export Excel/HTML reports.")
    _add_common_input_args(proc_parser)
    proc_parser.add_argument(
        "-o", "--output", type=str, default="Reporte_Analitico.xlsx", help="Output Excel file path"
    )
    proc_parser.add_argument(
        "-w",
        "--weighting",
        type=str,
        default=None,
        choices=list(VALID_WEIGHTINGS),
        help="Calibration weighting model (overrides profile/recipe default)",
    )
    proc_parser.add_argument("-u", "--unit", type=str, default=None, help="Reported unit (e.g. ug/L, mg/L, mg/kg)")
    proc_parser.add_argument("--qc", action="store_true", help="Include QA/QC evaluation worksheet in output Excel")
    proc_parser.add_argument(
        "--mode",
        type=str,
        default=None,
        choices=["standard", "split_dilution", "multidilution"],
        help="Excel report mode (default: recipe mode or 'standard')",
    )
    proc_parser.add_argument(
        "--high-analytes", type=str, default=None, help="Comma-separated high-concentration analytes for split_dilution"
    )
    proc_parser.add_argument(
        "--low-analytes", type=str, default=None, help="Comma-separated low-concentration analytes for split_dilution"
    )
    proc_parser.add_argument(
        "--analytes", type=str, default=None, help="Comma-separated subset of analytes to include in report"
    )
    proc_parser.add_argument(
        "--prep-groups", type=str, default=None, help="Comma-separated prep groups to include in report"
    )
    proc_parser.add_argument("--html", type=str, default=None, help="Optional path to export interactive HTML report")
    proc_parser.add_argument("--offline", action="store_true", help="Embed Plotly JS inline for offline HTML report")

    # Command: qc
    qc_parser = subparsers.add_parser("qc", help="Display QA/QC summary table on the console.")
    _add_common_input_args(qc_parser)

    # Command: diagnostics
    diag_parser = subparsers.add_parser("diagnostics", help="Run structured ICP-MS/OES diagnostics on a batch.")
    _add_common_input_args(diag_parser)
    diag_parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit with code 1 if any diagnostic alert has severity 'error'",
    )

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    if args.command == "process":
        print(f"Loading counts from: {args.counts}")
        batch, proc, profile, recipe, qc_limits = _load_and_process(args, cli_weighting=args.weighting)

        eff_loqs = dict(profile.default_loqs) if profile is not None else {}
        if recipe is not None and recipe.instrument_loqs:
            eff_loqs.update(recipe.instrument_loqs)

        eff_mode = args.mode or (recipe.report_mode if recipe is not None else "standard")
        eff_unit = args.unit or (recipe.unit if recipe is not None else None)
        eff_weighting = proc.weighting
        eff_include_qc = bool(args.qc or (recipe is not None and recipe.include_qc_sheet))
        eff_analytes = _parse_csv_list(args.analytes) or ((recipe.analytes or None) if recipe is not None else None)
        eff_prep_groups = _parse_csv_list(args.prep_groups) or (
            (recipe.prep_groups or None) if recipe is not None else None
        )
        scoped_samples = resolve_scoped_sample_ids(batch, eff_prep_groups)
        eff_title = (recipe.report_title or None) if recipe is not None else None

        print(f"Generating {eff_mode} formula Excel report: {args.output}")
        if eff_mode == "split_dilution":
            high_an = _parse_csv_list(args.high_analytes) or (
                list(recipe.high_analytes)
                if recipe is not None and recipe.high_analytes
                else (list(profile.high_analytes) if profile is not None else [])
            )
            low_an = _parse_csv_list(args.low_analytes) or (
                list(recipe.low_analytes)
                if recipe is not None and recipe.low_analytes
                else (list(profile.low_analytes) if profile is not None else [])
            )
            export_split_dilution_report(
                batch=batch,
                output_path=args.output,
                high_analytes=high_an,
                low_analytes=low_an,
                instrument_loqs=eff_loqs or None,
                high_units=recipe.high_units if recipe is not None else (profile.high_units if profile else "mg/L"),
                low_units=recipe.low_units if recipe is not None else (profile.low_units if profile else "ug/L"),
                weighting=eff_weighting,
                report_title=eff_title,
                exclude_washes=recipe.exclude_washes if recipe is not None else True,
                include_qc_sheet=eff_include_qc,
                qc_limits=qc_limits,
            )
        elif eff_mode == "multidilution":
            export_multidilution_report(
                batch=batch,
                output_path=args.output,
                instrument_loqs=eff_loqs or None,
                unit=eff_unit,
                analytes=eff_analytes,
                samples=scoped_samples,
                weighting=eff_weighting,
                report_title=eff_title,
                include_qc_sheet=eff_include_qc,
                qc_limits=qc_limits,
            )
        else:
            export_excel_formula_report(
                batch=batch,
                output_path=args.output,
                instrument_loqs=eff_loqs or None,
                analytes=eff_analytes,
                samples=scoped_samples,
                unit=eff_unit,
                weighting=eff_weighting,
                report_title=eff_title,
                include_qc_sheet=eff_include_qc,
                qc_limits=qc_limits,
            )

        if args.html:
            print(f"Generating interactive HTML report: {args.html}")
            export_html_report(
                batch=batch,
                processor=proc,
                output_path=args.html,
                report_title=eff_title,
                lab_name=profile.name if profile is not None else "ICP-MS / ICP-OES Laboratory",
                instrument_loqs=eff_loqs or None,
                unit=eff_unit,
                analytes=eff_analytes,
                samples=scoped_samples,
                is_limits=qc_limits.is_recovery,
                qc_limits=qc_limits,
                notes=(recipe.notes or None) if recipe is not None else None,
                offline=bool(args.offline),
            )

        print("Done successfully.")

    elif args.command == "qc":
        batch, _, _, _, qc_limits = _load_and_process(args)
        df_qc = get_qc_summary(
            batch,
            is_limits=qc_limits.is_recovery,
            ccv_limits=qc_limits.ccv,
            crm_limits=qc_limits.crm,
            spike_limits=qc_limits.spike,
            dup_rpd_max=qc_limits.dup_rpd_max,
        )
        print(df_qc.to_string(index=False))

    elif args.command == "diagnostics":
        batch, proc, profile, recipe, qc_limits = _load_and_process(args)
        eff_loqs = dict(profile.default_loqs) if profile is not None else {}
        if recipe is not None and recipe.instrument_loqs:
            eff_loqs.update(recipe.instrument_loqs)
        alerts = run_diagnostics(
            batch,
            proc,
            is_limits=qc_limits.is_recovery,
            max_rsd_pct=qc_limits.max_rsd_pct,
            min_r2=qc_limits.min_r2,
            max_cal_re_pct=qc_limits.max_cal_re_pct,
            max_low_std_re_pct=qc_limits.max_low_std_re_pct,
            instrument_loqs=eff_loqs or None,
        )
        df_diag = diagnostics_to_dataframe(alerts)
        if df_diag.empty:
            print("No diagnostic alerts.")
        else:
            print(df_diag.to_string(index=False))
        if args.fail_on_error and any(a.severity == "error" for a in alerts):
            sys.exit(1)


if __name__ == "__main__":
    main()
