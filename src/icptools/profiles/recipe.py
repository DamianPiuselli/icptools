"""Declarative TOML RunRecipe and co-locatable process_run.py code generator."""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from ..calibration import VALID_WEIGHTINGS
from ..models import Batch, SampleMatrix, SampleType, StandardMix
from ..pipeline import Processor
from .profile import QCLimits, _toml_key, _toml_val
from .standards_mixes import get_standard_mix

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

_VALID_PARSER_MODES = ("agilent", "generic")
_VALID_REPORT_MODES = ("standard", "split_dilution", "multidilution")


def _toml_inline_float_table(mapping: Dict[str, float]) -> str:
    """Formats a flat ``Dict[str, float]`` as a valid TOML 1.0 inline table."""
    pairs = [f"{_toml_key(k)} = {_toml_val(float(mapping[k]))}" for k in sorted(mapping)]
    return "{ " + ", ".join(pairs) + " }"


@dataclass
class SampleOverride:
    """Per-sample editable metadata, reclassification, client name, QC targets, or exclusion."""

    sample_id: str
    excluded: Optional[bool] = None
    exclusion_reason: Optional[str] = None
    client_name: Optional[str] = None
    sample_type: Optional[str] = None
    level: Optional[float] = None
    matrix: Optional[str] = None
    prep_group: Optional[str] = None
    mass: Optional[float] = None
    percent_humidity: Optional[float] = None
    final_volume: Optional[float] = None
    dilution_factor: Optional[float] = None
    parent_sample_id: Optional[str] = None
    expected_concentrations: Dict[str, float] = field(default_factory=dict)
    spike_concentrations: Dict[str, float] = field(default_factory=dict)


@dataclass
class RunRecipe:
    """Serializable, ISO 17025-auditable record of every ICP-MS/OES processing decision."""

    schema_version: str = "1.0"
    batch_name: str = ""
    parser_mode: Literal["agilent", "generic"] = "agilent"
    counts_sheet: Union[int, str] = "Sheet1"
    cal_sheet: Union[int, str] = "Sheet1"
    header_row: int = 0
    delimiter: Optional[str] = None
    decimal: str = "."
    sample_col: Optional[str] = None
    type_col: Optional[str] = None
    level_col: Optional[str] = None
    dilution_col: Optional[str] = None
    comment_col: Optional[str] = None
    analyte_cols: List[str] = field(default_factory=list)
    istd_cols: List[str] = field(default_factory=list)
    report_title: str = ""
    notes: str = ""

    excluded_samples: List[str] = field(default_factory=list)
    excluded_cal_points: Dict[str, List[str]] = field(default_factory=dict)

    default_weighting: str = "blank_offset"
    analyte_weightings: Dict[str, str] = field(default_factory=dict)
    analyte_to_is: Dict[str, str] = field(default_factory=dict)

    standard_mix_name: Optional[str] = None
    standard_mix_levels: Dict[str, float] = field(default_factory=dict)
    calibration_concentrations: Dict[str, Dict[str, float]] = field(default_factory=dict)

    instrument_loqs: Dict[str, float] = field(default_factory=dict)
    report_mode: Literal["standard", "split_dilution", "multidilution"] = "standard"
    unit: Optional[str] = None
    analytes: List[str] = field(default_factory=list)
    prep_groups: List[str] = field(default_factory=list)
    high_analytes: List[str] = field(default_factory=list)
    low_analytes: List[str] = field(default_factory=list)
    high_units: str = "mg/L"
    low_units: str = "ug/L"
    exclude_washes: bool = True
    include_qc_sheet: bool = True

    qc_limits: QCLimits = field(default_factory=QCLimits)
    sample_overrides: List[SampleOverride] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.parser_mode not in _VALID_PARSER_MODES:
            raise ValueError(f"Invalid parser_mode '{self.parser_mode}'. Expected one of {_VALID_PARSER_MODES}.")
        if self.default_weighting not in VALID_WEIGHTINGS:
            raise ValueError(
                f"Invalid default_weighting '{self.default_weighting}'. Expected one of {VALID_WEIGHTINGS}."
            )
        for analyte, wt in self.analyte_weightings.items():
            if wt not in VALID_WEIGHTINGS:
                raise ValueError(
                    f"Invalid weighting '{wt}' for analyte '{analyte}'. Expected one of {VALID_WEIGHTINGS}."
                )
        if self.report_mode not in _VALID_REPORT_MODES:
            raise ValueError(f"Invalid report_mode '{self.report_mode}'. Expected one of {_VALID_REPORT_MODES}.")
        if self.header_row < 0:
            raise ValueError(f"header_row cannot be negative (got {self.header_row}).")
        for sid, conc_map in self.calibration_concentrations.items():
            for analyte, val in conc_map.items():
                if float(val) < 0.0:
                    raise ValueError(
                        f"Calibration concentration for '{analyte}' in standard '{sid}' must be >= 0.0 (got {val})."
                    )

    def to_toml(self) -> str:
        lines: List[str] = ["[recipe]"]
        lines.append(f"schema_version = {_toml_val(self.schema_version)}")
        if self.batch_name:
            lines.append(f"batch_name = {_toml_val(self.batch_name)}")
        lines.append(f"parser_mode = {_toml_val(self.parser_mode)}")
        lines.append(f"counts_sheet = {_toml_val(self.counts_sheet)}")
        lines.append(f"cal_sheet = {_toml_val(self.cal_sheet)}")
        if self.header_row != 0:
            lines.append(f"header_row = {_toml_val(int(self.header_row))}")
        if self.delimiter is not None:
            lines.append(f"delimiter = {_toml_val(self.delimiter)}")
        if self.decimal != ".":
            lines.append(f"decimal = {_toml_val(self.decimal)}")
        if self.report_title:
            lines.append(f"report_title = {_toml_val(self.report_title)}")
        if self.notes:
            lines.append(f"notes = {_toml_val(self.notes)}")

        if any(
            (
                self.sample_col,
                self.type_col,
                self.level_col,
                self.dilution_col,
                self.comment_col,
                self.analyte_cols,
                self.istd_cols,
            )
        ):
            lines.extend(["", "[recipe.columns]"])
            if self.sample_col is not None:
                lines.append(f"sample_col = {_toml_val(self.sample_col)}")
            if self.type_col is not None:
                lines.append(f"type_col = {_toml_val(self.type_col)}")
            if self.level_col is not None:
                lines.append(f"level_col = {_toml_val(self.level_col)}")
            if self.dilution_col is not None:
                lines.append(f"dilution_col = {_toml_val(self.dilution_col)}")
            if self.comment_col is not None:
                lines.append(f"comment_col = {_toml_val(self.comment_col)}")
            if self.analyte_cols:
                lines.append(f"analyte_cols = {_toml_val(list(self.analyte_cols))}")
            if self.istd_cols:
                lines.append(f"istd_cols = {_toml_val(list(self.istd_cols))}")

        lines.extend(["", "[exclusions]"])
        lines.append(f"excluded_samples = {_toml_val(list(self.excluded_samples))}")
        if self.excluded_cal_points:
            lines.extend(["", "[exclusions.cal_points]"])
            for analyte in sorted(self.excluded_cal_points):
                lines.append(f"{_toml_key(analyte)} = {_toml_val(list(self.excluded_cal_points[analyte]))}")

        lines.extend(["", "[calibration]"])
        lines.append(f"default_weighting = {_toml_val(self.default_weighting)}")
        if self.standard_mix_name is not None:
            lines.append(f"standard_mix_name = {_toml_val(self.standard_mix_name)}")

        if self.analyte_weightings:
            lines.extend(["", "[calibration.analyte_weightings]"])
            for a in sorted(self.analyte_weightings):
                lines.append(f"{_toml_key(a)} = {_toml_val(self.analyte_weightings[a])}")

        if self.analyte_to_is:
            lines.extend(["", "[calibration.analyte_to_is]"])
            for a in sorted(self.analyte_to_is):
                lines.append(f"{_toml_key(a)} = {_toml_val(self.analyte_to_is[a])}")

        if self.standard_mix_levels:
            lines.extend(["", "[calibration.standard_mix_levels]"])
            for lvl in sorted(self.standard_mix_levels):
                lines.append(f"{_toml_key(lvl)} = {_toml_val(float(self.standard_mix_levels[lvl]))}")

        if self.calibration_concentrations:
            for sid in sorted(self.calibration_concentrations):
                conc_map = self.calibration_concentrations[sid]
                if not conc_map:
                    continue
                lines.extend(["", f"[calibration.concentrations.{_toml_key(sid)}]"])
                for analyte in sorted(conc_map):
                    lines.append(f"{_toml_key(analyte)} = {_toml_val(float(conc_map[analyte]))}")

        if self.instrument_loqs:
            lines.extend(["", "[instrument_loqs]"])
            for a in sorted(self.instrument_loqs):
                lines.append(f"{_toml_key(a)} = {_toml_val(float(self.instrument_loqs[a]))}")

        lines.extend(["", "[report]"])
        lines.append(f"mode = {_toml_val(self.report_mode)}")
        if self.unit is not None:
            lines.append(f"unit = {_toml_val(self.unit)}")
        if self.analytes:
            lines.append(f"analytes = {_toml_val(list(self.analytes))}")
        if self.prep_groups:
            lines.append(f"prep_groups = {_toml_val(list(self.prep_groups))}")
        if self.high_analytes:
            lines.append(f"high_analytes = {_toml_val(list(self.high_analytes))}")
        if self.low_analytes:
            lines.append(f"low_analytes = {_toml_val(list(self.low_analytes))}")
        lines.append(f"high_units = {_toml_val(self.high_units)}")
        lines.append(f"low_units = {_toml_val(self.low_units)}")
        lines.append(f"exclude_washes = {_toml_val(self.exclude_washes)}")
        lines.append(f"include_qc_sheet = {_toml_val(self.include_qc_sheet)}")

        lines.extend(["", "[qc_limits]"])
        lines.extend(self.qc_limits.to_toml_lines())

        for ov in self.sample_overrides:
            lines.extend(["", "[[sample_overrides]]"])
            lines.append(f"sample_id = {_toml_val(ov.sample_id)}")
            if ov.excluded is not None:
                lines.append(f"excluded = {_toml_val(ov.excluded)}")
            if ov.exclusion_reason is not None:
                lines.append(f"exclusion_reason = {_toml_val(ov.exclusion_reason)}")
            if ov.client_name is not None:
                lines.append(f"client_name = {_toml_val(ov.client_name)}")
            if ov.sample_type is not None:
                lines.append(f"sample_type = {_toml_val(ov.sample_type)}")
            if ov.level is not None:
                lines.append(f"level = {_toml_val(float(ov.level))}")
            if ov.matrix is not None:
                lines.append(f"matrix = {_toml_val(ov.matrix)}")
            if ov.prep_group is not None:
                lines.append(f"prep_group = {_toml_val(ov.prep_group)}")
            if ov.mass is not None:
                lines.append(f"mass = {_toml_val(float(ov.mass))}")
            if ov.percent_humidity is not None:
                lines.append(f"percent_humidity = {_toml_val(float(ov.percent_humidity))}")
            if ov.final_volume is not None:
                lines.append(f"final_volume = {_toml_val(float(ov.final_volume))}")
            if ov.dilution_factor is not None:
                lines.append(f"dilution_factor = {_toml_val(float(ov.dilution_factor))}")
            if ov.parent_sample_id is not None:
                lines.append(f"parent_sample_id = {_toml_val(ov.parent_sample_id)}")
            if ov.expected_concentrations:
                lines.append(f"expected_concentrations = {_toml_inline_float_table(ov.expected_concentrations)}")
            if ov.spike_concentrations:
                lines.append(f"spike_concentrations = {_toml_inline_float_table(ov.spike_concentrations)}")

        return "\n".join(lines) + "\n"

    def save_toml(self, filepath: Union[str, Path]) -> None:
        Path(filepath).write_text(self.to_toml(), encoding="utf-8")

    @classmethod
    def from_toml_text(cls, content: str, source_name: str = "<string>") -> "RunRecipe":
        raw: Dict[str, Any] = tomllib.loads(content)
        if not isinstance(raw, dict):
            raise ValueError(f"Recipe '{source_name}' must parse into a TOML table.")

        rec = raw.get("recipe", {})
        rec_cols = rec.get("columns", {}) if isinstance(rec.get("columns"), dict) else {}
        exc = raw.get("exclusions", {})
        cal = raw.get("calibration", {})
        loqs_raw = raw.get("instrument_loqs", {})
        rep = raw.get("report", {})
        qc_raw = raw.get("qc_limits", {})
        ov_raw = raw.get("sample_overrides", [])

        cal_pts_raw = exc.get("cal_points", {})
        excluded_cal_points = (
            {str(k): [str(p) for p in v] for k, v in cal_pts_raw.items()} if isinstance(cal_pts_raw, dict) else {}
        )

        overrides: List[SampleOverride] = []
        if isinstance(ov_raw, list):
            for entry in ov_raw:
                if not isinstance(entry, dict) or not entry.get("sample_id"):
                    continue
                overrides.append(
                    SampleOverride(
                        sample_id=str(entry["sample_id"]),
                        excluded=bool(entry["excluded"]) if "excluded" in entry else None,
                        exclusion_reason=(
                            str(entry["exclusion_reason"]) if entry.get("exclusion_reason") is not None else None
                        ),
                        client_name=str(entry["client_name"]) if entry.get("client_name") is not None else None,
                        sample_type=str(entry["sample_type"]) if entry.get("sample_type") is not None else None,
                        level=float(entry["level"]) if entry.get("level") is not None else None,
                        matrix=str(entry["matrix"]) if entry.get("matrix") is not None else None,
                        prep_group=str(entry["prep_group"]) if entry.get("prep_group") is not None else None,
                        mass=float(entry["mass"]) if entry.get("mass") is not None else None,
                        percent_humidity=(
                            float(entry["percent_humidity"]) if entry.get("percent_humidity") is not None else None
                        ),
                        final_volume=float(entry["final_volume"]) if entry.get("final_volume") is not None else None,
                        dilution_factor=(
                            float(entry["dilution_factor"]) if entry.get("dilution_factor") is not None else None
                        ),
                        parent_sample_id=(
                            str(entry["parent_sample_id"]) if entry.get("parent_sample_id") is not None else None
                        ),
                        expected_concentrations=(
                            {str(k): float(v) for k, v in entry["expected_concentrations"].items()}
                            if isinstance(entry.get("expected_concentrations"), dict)
                            else {}
                        ),
                        spike_concentrations=(
                            {str(k): float(v) for k, v in entry["spike_concentrations"].items()}
                            if isinstance(entry.get("spike_concentrations"), dict)
                            else {}
                        ),
                    )
                )

        cal_concs_raw = cal.get("concentrations", {})
        cal_concentrations: Dict[str, Dict[str, float]] = {}
        if isinstance(cal_concs_raw, dict):
            for sid, cmap in cal_concs_raw.items():
                if isinstance(cmap, dict):
                    cal_concentrations[str(sid)] = {str(a): float(v) for a, v in cmap.items()}

        return cls(
            schema_version=str(rec.get("schema_version", "1.0")),
            batch_name=str(rec.get("batch_name", "")),
            parser_mode=str(rec.get("parser_mode", "agilent")),  # type: ignore[arg-type]
            counts_sheet=rec.get("counts_sheet", "Sheet1"),
            cal_sheet=rec.get("cal_sheet", "Sheet1"),
            header_row=int(rec.get("header_row", 0)),
            delimiter=str(rec["delimiter"]) if rec.get("delimiter") is not None else None,
            decimal=str(rec.get("decimal", ".")),
            sample_col=str(rec_cols["sample_col"]) if rec_cols.get("sample_col") is not None else None,
            type_col=str(rec_cols["type_col"]) if rec_cols.get("type_col") is not None else None,
            level_col=str(rec_cols["level_col"]) if rec_cols.get("level_col") is not None else None,
            dilution_col=str(rec_cols["dilution_col"]) if rec_cols.get("dilution_col") is not None else None,
            comment_col=str(rec_cols["comment_col"]) if rec_cols.get("comment_col") is not None else None,
            analyte_cols=[str(c) for c in rec_cols.get("analyte_cols", [])],
            istd_cols=[str(c) for c in rec_cols.get("istd_cols", [])],
            report_title=str(rec.get("report_title", "")),
            notes=str(rec.get("notes", "")),
            excluded_samples=[str(s) for s in exc.get("excluded_samples", [])],
            excluded_cal_points=excluded_cal_points,
            default_weighting=str(cal.get("default_weighting", "blank_offset")),
            analyte_weightings={str(k): str(v) for k, v in cal.get("analyte_weightings", {}).items()},
            analyte_to_is={str(k): str(v) for k, v in cal.get("analyte_to_is", {}).items()},
            standard_mix_name=(str(cal["standard_mix_name"]) if cal.get("standard_mix_name") is not None else None),
            standard_mix_levels={str(k): float(v) for k, v in cal.get("standard_mix_levels", {}).items()},
            calibration_concentrations=cal_concentrations,
            instrument_loqs={str(k): float(v) for k, v in loqs_raw.items()} if isinstance(loqs_raw, dict) else {},
            report_mode=str(rep.get("mode", "standard")),  # type: ignore[arg-type]
            unit=str(rep["unit"]) if rep.get("unit") is not None else None,
            analytes=[str(a) for a in rep.get("analytes", [])],
            prep_groups=[str(pg) for pg in rep.get("prep_groups", [])],
            high_analytes=[str(a) for a in rep.get("high_analytes", [])],
            low_analytes=[str(a) for a in rep.get("low_analytes", [])],
            high_units=str(rep.get("high_units", "mg/L")),
            low_units=str(rep.get("low_units", "ug/L")),
            exclude_washes=bool(rep.get("exclude_washes", True)),
            include_qc_sheet=bool(rep.get("include_qc_sheet", True)),
            qc_limits=QCLimits.from_dict(qc_raw) if isinstance(qc_raw, dict) else QCLimits(),
            sample_overrides=overrides,
        )

    @classmethod
    def from_toml(cls, filepath: Union[str, Path]) -> "RunRecipe":
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"RunRecipe TOML file not found: {path}")
        return cls.from_toml_text(path.read_text(encoding="utf-8"), source_name=str(path))

    def apply_to_batch(
        self,
        batch: Batch,
        *,
        process: bool = True,
        custom_mixes: Optional[Dict[str, StandardMix]] = None,
    ) -> Processor:
        """Applies all recipe settings, overrides, exclusions, and calibration mappings deterministically."""
        batch.reset_exclusions()

        # Apply sample overrides BEFORE calibration so reclassified sample_type and level take effect first
        type_by_val = {t.value.upper(): t for t in SampleType}
        matrix_by_val = {m.value.lower(): m for m in SampleMatrix}
        for ov in self.sample_overrides:
            sample = batch.get_sample(ov.sample_id)
            if sample is None:
                continue
            if ov.client_name is not None:
                sample.client_name = ov.client_name
            if ov.sample_type is not None and ov.sample_type.upper() in type_by_val:
                sample.sample_type = type_by_val[ov.sample_type.upper()]
            if ov.level is not None:
                sample.level = float(ov.level)
            if ov.matrix is not None and ov.matrix.lower() in matrix_by_val:
                sample.matrix = matrix_by_val[ov.matrix.lower()]
            if ov.prep_group is not None:
                sample.prep_group = ov.prep_group
            if ov.mass is not None and ov.mass > 0:
                sample.mass = ov.mass
            if ov.percent_humidity is not None and 0.0 <= ov.percent_humidity < 100.0:
                sample.percent_humidity = ov.percent_humidity
            if ov.final_volume is not None and ov.final_volume > 0:
                sample.final_volume = ov.final_volume
            if ov.dilution_factor is not None and ov.dilution_factor > 0:
                sample.dilution_factor = ov.dilution_factor
            if ov.parent_sample_id is not None:
                sample.parent_sample_id = ov.parent_sample_id
            if ov.expected_concentrations:
                sample.expected_concentrations = {k: float(v) for k, v in ov.expected_concentrations.items()}
            if ov.spike_concentrations:
                sample.spike_concentrations = {k: float(v) for k, v in ov.spike_concentrations.items()}
            if ov.excluded is True:
                sample.excluded = True
                sample.exclusion_reason = ov.exclusion_reason
            elif ov.excluded is False:
                sample.excluded = False
                sample.exclusion_reason = None

        if self.analyte_to_is:
            for a, istd in self.analyte_to_is.items():
                if a not in batch.analytes:
                    continue
                if not istd or istd == "(None)":
                    batch.analyte_to_is.pop(a, None)
                elif istd in batch.analytes:
                    batch.analyte_to_is[a] = istd

        if self.analyte_weightings:
            batch.analyte_weightings = dict(self.analyte_weightings)

        if self.standard_mix_name and self.standard_mix_levels:
            mix = get_standard_mix(self.standard_mix_name, custom_mixes=custom_mixes)
            if mix is None:
                raise ValueError(f"Unknown standard mix '{self.standard_mix_name}'.")
            batch.apply_standard_mix(mix, levels=self.standard_mix_levels)

        if self.calibration_concentrations:
            quant_names = {a_name for a_name, a in batch.analytes.items() if not a.is_internal_standard}
            # Clear prior calibration concentrations ONLY on BLANK/STANDARD rows (never touch QC/CCV/CRM/SPIKE)
            for s in batch.samples:
                if s.sample_type in (SampleType.BLANK, SampleType.STANDARD):
                    for qname in list(s.known_concentrations.keys()):
                        if qname in quant_names or not quant_names:
                            del s.known_concentrations[qname]
            for sid, conc_map in self.calibration_concentrations.items():
                sample = batch.get_sample(sid)
                if sample is None:
                    continue
                for analyte_name, val in conc_map.items():
                    sample.known_concentrations[analyte_name] = float(val)
                if sample.sample_type == SampleType.UNKNOWN and conc_map:
                    sample.sample_type = (
                        SampleType.BLANK if all(float(v) == 0.0 for v in conc_map.values()) else SampleType.STANDARD
                    )

        for sid in self.excluded_samples:
            sample = batch.get_sample(sid)
            if sample is not None:
                sample.excluded = True

        for analyte, pts in self.excluded_cal_points.items():
            for sid in pts:
                batch.exclude_calibration_point(analyte, sid)

        proc = Processor(batch, weighting=self.default_weighting)
        if process:
            proc.process()
        return proc

    @classmethod
    def from_batch(
        cls,
        batch: Batch,
        processor: Optional[Processor] = None,
        *,
        report_mode: Literal["standard", "split_dilution", "multidilution"] = "standard",
        instrument_loqs: Optional[Dict[str, float]] = None,
        high_analytes: Optional[List[str]] = None,
        low_analytes: Optional[List[str]] = None,
        high_units: str = "mg/L",
        low_units: str = "ug/L",
        unit: Optional[str] = None,
        report_title: str = "",
        notes: str = "",
        qc_limits: Optional[QCLimits] = None,
        include_qc_sheet: bool = True,
    ) -> "RunRecipe":
        """Captures the current state of a Batch (and optional Processor) into a RunRecipe."""
        excluded_samples = [s.sample_id for s in batch.samples if s.excluded]
        overrides: List[SampleOverride] = []
        for s in batch.samples:
            if s.excluded or s.client_name is not None or s.expected_concentrations or s.spike_concentrations:
                overrides.append(
                    SampleOverride(
                        sample_id=s.sample_id,
                        excluded=s.excluded if s.excluded else None,
                        exclusion_reason=s.exclusion_reason,
                        client_name=s.client_name,
                        expected_concentrations={k: float(v) for k, v in s.expected_concentrations.items()},
                        spike_concentrations={k: float(v) for k, v in s.spike_concentrations.items()},
                    )
                )
        quant_names = {a_name for a_name, a in batch.analytes.items() if not a.is_internal_standard}
        cal_concentrations: Dict[str, Dict[str, float]] = {}
        for s in batch.samples:
            if not s.excluded and s.sample_type in (SampleType.BLANK, SampleType.STANDARD):
                cmap = {k: float(v) for k, v in s.known_concentrations.items() if (k in quant_names or not quant_names)}
                if cmap:
                    cal_concentrations[s.sample_id] = cmap
        return cls(
            batch_name=batch.name,
            report_title=report_title,
            notes=notes,
            excluded_samples=excluded_samples,
            excluded_cal_points={k: list(v) for k, v in batch.excluded_cal_points.items()},
            default_weighting=processor.weighting if processor is not None else "blank_offset",
            analyte_weightings=dict(batch.analyte_weightings),
            analyte_to_is=dict(batch.analyte_to_is),
            calibration_concentrations=cal_concentrations,
            instrument_loqs=dict(instrument_loqs or {}),
            report_mode=report_mode,
            unit=unit,
            high_analytes=list(high_analytes or []),
            low_analytes=list(low_analytes or []),
            high_units=high_units,
            low_units=low_units,
            include_qc_sheet=include_qc_sheet,
            qc_limits=qc_limits if qc_limits is not None else QCLimits(),
            sample_overrides=overrides,
        )

    def generate_python_script(
        self,
        counts_filename: str = "FQ_COUNTS.xlsx",
        cal_filename: Optional[str] = "CAL.xlsx",
        prep_filename: Optional[str] = None,
        output_filename: str = "Analytical_Report.xlsx",
    ) -> str:
        """
        Generates a standalone, co-locatable ``process_run.py`` script that reproduces
        this RunRecipe deterministically alongside raw data files.
        """
        recipe_toml = self.to_toml()
        load_lines: List[str] = []
        if self.parser_mode == "generic":
            extra_args: List[str] = []
            if self.sample_col is not None:
                extra_args.append(f"sample_col={self.sample_col!r}")
            if self.type_col is not None:
                extra_args.append(f"type_col={self.type_col!r}")
            if self.level_col is not None:
                extra_args.append(f"level_col={self.level_col!r}")
            if self.dilution_col is not None:
                extra_args.append(f"dilution_col={self.dilution_col!r}")
            if self.comment_col is not None:
                extra_args.append(f"comment_col={self.comment_col!r}")
            if self.analyte_cols:
                extra_args.append(f"analyte_cols={self.analyte_cols!r}")
            if self.istd_cols:
                extra_args.append(f"istd_cols={self.istd_cols!r}")
            extra_str = (", " + ", ".join(extra_args)) if extra_args else ""
            load_lines.append(
                f"batch = parse_generic_counts(DATA_DIR / {json.dumps(counts_filename)}, "
                f"sheet_name={self.counts_sheet!r}, header_row={self.header_row}, "
                f"delimiter={self.delimiter!r}, decimal={self.decimal!r}{extra_str})"
            )
        else:
            load_lines.append(
                f"batch = parse_agilent_counts(DATA_DIR / {json.dumps(counts_filename)}, "
                f"sheet_name={self.counts_sheet!r})"
            )
        if cal_filename:
            load_lines.append(
                f"apply_calibration_table(batch, parse_agilent_calibration("
                f"DATA_DIR / {json.dumps(cal_filename)}, sheet_name={self.cal_sheet!r}))"
            )
        if prep_filename:
            load_lines.append(f"apply_sample_prep(batch, DATA_DIR / {json.dumps(prep_filename)})")

        scope_lines: List[str] = []
        if self.prep_groups:
            scope_lines.append(
                "scoped_samples = [s.sample_id for s in batch.samples "
                "if not s.excluded and (s.prep_group or '') in set(recipe.prep_groups)]"
            )

        if self.report_mode == "split_dilution":
            if self.prep_groups:
                scope_lines.append(
                    "high_samples = [sid for sid in scoped_samples "
                    "if (s := batch.get_sample(sid)) is not None and s.dilution_factor > 1.0]"
                )
                scope_lines.append(
                    "low_samples = [sid for sid in scoped_samples "
                    "if (s := batch.get_sample(sid)) is not None and s.dilution_factor <= 1.0]"
                )
            extra_split = "    high_samples=high_samples,\n    low_samples=low_samples,\n" if self.prep_groups else ""
            export_call = (
                "export_split_dilution_report(\n"
                "    batch=batch,\n"
                "    output_path=OUTPUT_PATH,\n"
                "    high_analytes=recipe.high_analytes,\n"
                "    low_analytes=recipe.low_analytes,\n"
                f"{extra_split}"
                "    instrument_loqs=recipe.instrument_loqs or None,\n"
                "    high_units=recipe.high_units,\n"
                "    low_units=recipe.low_units,\n"
                "    weighting=recipe.default_weighting,\n"
                "    report_title=recipe.report_title or None,\n"
                "    exclude_washes=recipe.exclude_washes,\n"
                "    include_qc_sheet=recipe.include_qc_sheet,\n"
                "    qc_limits=recipe.qc_limits,\n"
                ")"
            )
        elif self.report_mode == "multidilution":
            extra_md = "    samples=scoped_samples,\n" if self.prep_groups else ""
            export_call = (
                "export_multidilution_report(\n"
                "    batch=batch,\n"
                "    output_path=OUTPUT_PATH,\n"
                "    analytes=recipe.analytes or None,\n"
                f"{extra_md}"
                "    instrument_loqs=recipe.instrument_loqs or None,\n"
                "    unit=recipe.unit,\n"
                "    weighting=recipe.default_weighting,\n"
                "    report_title=recipe.report_title or None,\n"
                "    include_qc_sheet=recipe.include_qc_sheet,\n"
                "    qc_limits=recipe.qc_limits,\n"
                ")"
            )
        else:
            extra_std = "    samples=scoped_samples,\n" if self.prep_groups else ""
            export_call = (
                "export_excel_formula_report(\n"
                "    batch=batch,\n"
                "    output_path=OUTPUT_PATH,\n"
                "    analytes=recipe.analytes or None,\n"
                f"{extra_std}"
                "    instrument_loqs=recipe.instrument_loqs or None,\n"
                "    unit=recipe.unit,\n"
                "    weighting=recipe.default_weighting,\n"
                "    report_title=recipe.report_title or None,\n"
                "    include_qc_sheet=recipe.include_qc_sheet,\n"
                "    qc_limits=recipe.qc_limits,\n"
                ")"
            )

        body_load = "\n    ".join(load_lines)
        body_scope = ("\n    " + "\n    ".join(scope_lines)) if scope_lines else ""
        indented_export = export_call.replace("\n", "\n    ")
        escaped_toml = recipe_toml.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')

        return (
            '"""Auto-generated reproducible icptools processing script.\n'
            "Co-locate this file with the raw data exports for ISO/IEC 17025 provenance.\n"
            '"""\n\n'
            "from pathlib import Path\n\n"
            "from icptools import (\n"
            "    RunRecipe,\n"
            "    apply_calibration_table,\n"
            "    apply_sample_prep,\n"
            "    export_excel_formula_report,\n"
            "    export_multidilution_report,\n"
            "    export_split_dilution_report,\n"
            "    get_calibration_summary,\n"
            "    parse_agilent_calibration,\n"
            "    parse_agilent_counts,\n"
            "    parse_generic_counts,\n"
            ")\n\n"
            "DATA_DIR = Path(__file__).resolve().parent\n"
            f"OUTPUT_PATH = DATA_DIR / {json.dumps(output_filename)}\n\n"
            f'RECIPE_TOML = """\n{escaped_toml}"""\n\n\n'
            "def main() -> None:\n"
            "    recipe = RunRecipe.from_toml_text(RECIPE_TOML)\n"
            f"    {body_load}\n"
            "    proc = recipe.apply_to_batch(batch, process=True)\n"
            f"    print(get_calibration_summary(proc).to_string(index=False)){body_scope}\n"
            f"    {indented_export}\n"
            '    print(f"Saved Excel report to: {OUTPUT_PATH}")\n\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
