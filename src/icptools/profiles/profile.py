"""TOML-based LabProfile and QCLimits definitions for reusable ICP-MS/OES laboratory setups."""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from ..calibration import VALID_WEIGHTINGS
from ..models import Batch, StandardMix

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def _toml_key(key: str) -> str:
    """Formats a TOML bare or quoted table key safely."""
    if key and all(ch.isalnum() or ch in ("_", "-") for ch in key):
        return key
    return json.dumps(key)


def _toml_val(value: Any) -> str:
    """Formats a Python scalar, flat list, or tuple as a valid TOML literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_val(item) for item in value) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


def _parse_bounds(raw: Any, default: Tuple[float, float], label: str) -> Tuple[float, float]:
    if raw is None:
        return default
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f"QC limit '{label}' must be a 2-element list [low, high].")
    lo, hi = float(raw[0]), float(raw[1])
    if lo >= hi:
        raise ValueError(f"QC limit '{label}' must satisfy low < high (got [{lo}, {hi}]).")
    return (lo, hi)


@dataclass
class QCLimits:
    """Configurable ISO 17025 / EPA QA/QC and diagnostic thresholds."""

    is_recovery: Tuple[float, float] = (70.0, 120.0)
    ccv: Tuple[float, float] = (90.0, 110.0)
    crm: Tuple[float, float] = (80.0, 120.0)
    spike: Tuple[float, float] = (75.0, 125.0)
    dup_rpd_max: float = 20.0
    max_rsd_pct: float = 10.0
    min_r2: float = 0.995
    max_cal_re_pct: float = 15.0
    max_low_std_re_pct: float = 20.0

    def to_toml_lines(self) -> list[str]:
        return [
            f"is_recovery = {_toml_val(list(self.is_recovery))}",
            f"ccv = {_toml_val(list(self.ccv))}",
            f"crm = {_toml_val(list(self.crm))}",
            f"spike = {_toml_val(list(self.spike))}",
            f"dup_rpd_max = {_toml_val(float(self.dup_rpd_max))}",
            f"max_rsd_pct = {_toml_val(float(self.max_rsd_pct))}",
            f"min_r2 = {_toml_val(float(self.min_r2))}",
            f"max_cal_re_pct = {_toml_val(float(self.max_cal_re_pct))}",
            f"max_low_std_re_pct = {_toml_val(float(self.max_low_std_re_pct))}",
        ]

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "QCLimits":
        return cls(
            is_recovery=_parse_bounds(raw.get("is_recovery"), (70.0, 120.0), "is_recovery"),
            ccv=_parse_bounds(raw.get("ccv"), (90.0, 110.0), "ccv"),
            crm=_parse_bounds(raw.get("crm"), (80.0, 120.0), "crm"),
            spike=_parse_bounds(raw.get("spike"), (75.0, 125.0), "spike"),
            dup_rpd_max=float(raw.get("dup_rpd_max", 20.0)),
            max_rsd_pct=float(raw.get("max_rsd_pct", 10.0)),
            min_r2=float(raw.get("min_r2", 0.995)),
            max_cal_re_pct=float(raw.get("max_cal_re_pct", 15.0)),
            max_low_std_re_pct=float(raw.get("max_low_std_re_pct", 20.0)),
        )


@dataclass
class LabProfile:
    """Reusable external TOML laboratory configuration for ICP-MS / ICP-OES workflows."""

    name: str
    short_name: Optional[str] = None
    logo_path: Optional[str] = None
    default_weighting: str = "blank_offset"
    preferred_istd_map: Dict[str, str] = field(default_factory=dict)
    default_loqs: Dict[str, float] = field(default_factory=dict)
    qc_limits: QCLimits = field(default_factory=QCLimits)
    standard_mixes: Dict[str, StandardMix] = field(default_factory=dict)
    source_path: Optional[Path] = None

    def __post_init__(self) -> None:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("LabProfile 'name' must be a non-empty string.")
        if self.default_weighting not in VALID_WEIGHTINGS:
            raise ValueError(
                f"Invalid default_weighting '{self.default_weighting}'. Expected one of {VALID_WEIGHTINGS}."
            )

    def to_toml(self) -> str:
        lines: list[str] = ["[lab]"]
        lines.append(f"name = {_toml_val(self.name)}")
        if self.short_name is not None:
            lines.append(f"short_name = {_toml_val(self.short_name)}")
        if self.logo_path is not None:
            lines.append(f"logo_path = {_toml_val(self.logo_path)}")

        lines.extend(["", "[defaults]"])
        lines.append(f"weighting = {_toml_val(self.default_weighting)}")

        if self.preferred_istd_map:
            lines.extend(["", "[preferred_istd]"])
            for k in sorted(self.preferred_istd_map):
                lines.append(f"{_toml_key(k)} = {_toml_val(self.preferred_istd_map[k])}")

        if self.default_loqs:
            lines.extend(["", "[default_loqs]"])
            for k in sorted(self.default_loqs):
                lines.append(f"{_toml_key(k)} = {_toml_val(float(self.default_loqs[k]))}")

        lines.extend(["", "[qc_limits]"])
        lines.extend(self.qc_limits.to_toml_lines())

        for mix_key in sorted(self.standard_mixes):
            mix = self.standard_mixes[mix_key]
            lines.extend(["", f"[standard_mixes.{_toml_key(mix_key)}]"])
            lines.append(f"name = {_toml_val(mix.name)}")
            if mix.reference_element is not None:
                lines.append(f"reference_element = {_toml_val(mix.reference_element)}")
            lines.extend(["", f"[standard_mixes.{_toml_key(mix_key)}.stock_concentrations]"])
            for elem in sorted(mix.stock_concentrations):
                lines.append(f"{_toml_key(elem)} = {_toml_val(float(mix.stock_concentrations[elem]))}")

        return "\n".join(lines) + "\n"

    def save_toml(self, filepath: Union[str, Path]) -> None:
        Path(filepath).write_text(self.to_toml(), encoding="utf-8")

    @classmethod
    def from_toml_text(cls, content: str, source_name: str = "<string>") -> "LabProfile":
        raw: Dict[str, Any] = tomllib.loads(content)
        lab_sec = raw.get("lab")
        if not isinstance(lab_sec, dict) or not str(lab_sec.get("name", "")).strip():
            raise ValueError(f"Lab profile '{source_name}' must define a non-empty [lab].name string.")

        defaults_sec = raw.get("defaults", {})
        istd_sec = raw.get("preferred_istd", {})
        loqs_sec = raw.get("default_loqs", {})
        qc_sec = raw.get("qc_limits", {})
        mixes_sec = raw.get("standard_mixes", {})

        preferred_istd = {str(k): str(v) for k, v in istd_sec.items()} if isinstance(istd_sec, dict) else {}
        default_loqs = {str(k): float(v) for k, v in loqs_sec.items()} if isinstance(loqs_sec, dict) else {}
        qc_limits = QCLimits.from_dict(qc_sec) if isinstance(qc_sec, dict) else QCLimits()

        mixes: Dict[str, StandardMix] = {}
        if isinstance(mixes_sec, dict):
            for mix_key, mix_raw in mixes_sec.items():
                if not isinstance(mix_raw, dict):
                    raise ValueError(f"[standard_mixes.{mix_key}] must be a TOML table.")
                stocks_raw = mix_raw.get("stock_concentrations", {})
                stocks = {str(k): float(v) for k, v in stocks_raw.items()} if isinstance(stocks_raw, dict) else {}
                ref_raw = mix_raw.get("reference_element")
                mixes[str(mix_key)] = StandardMix(
                    name=str(mix_raw.get("name", mix_key)),
                    stock_concentrations=stocks,
                    reference_element=str(ref_raw) if ref_raw is not None else None,
                )

        short_raw = lab_sec.get("short_name")
        logo_raw = lab_sec.get("logo_path")
        return cls(
            name=str(lab_sec["name"]).strip(),
            short_name=str(short_raw).strip() if short_raw is not None else None,
            logo_path=str(logo_raw).strip() if logo_raw is not None else None,
            default_weighting=str(defaults_sec.get("weighting", "blank_offset")),
            preferred_istd_map=preferred_istd,
            default_loqs=default_loqs,
            qc_limits=qc_limits,
            standard_mixes=mixes,
        )

    @classmethod
    def from_toml(cls, filepath: Union[str, Path]) -> "LabProfile":
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"LabProfile TOML file not found: {path}")
        profile = cls.from_toml_text(path.read_text(encoding="utf-8"), source_name=str(path))
        profile.source_path = path
        return profile

    def apply_istd_preferences(self, batch: Batch) -> Batch:
        """Applies preferred analyte/element-to-ISTD pairings when matching ISTDs exist in ``batch``."""
        if not self.preferred_istd_map:
            return batch
        for analyte_name, analyte in batch.analytes.items():
            if analyte.is_internal_standard:
                continue
            target_is = self.preferred_istd_map.get(analyte_name) or self.preferred_istd_map.get(analyte.element)
            if target_is is None:
                continue
            if target_is in batch.analytes and batch.analytes[target_is].is_internal_standard:
                batch.analyte_to_is[analyte_name] = target_is
            else:
                match = next(
                    (
                        name
                        for name, a in batch.analytes.items()
                        if a.is_internal_standard and a.element.lower() == target_is.lower()
                    ),
                    None,
                )
                if match is not None:
                    batch.analyte_to_is[analyte_name] = match
        return batch
