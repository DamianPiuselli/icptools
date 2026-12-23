"""TOML-based LabProfile and QCLimits definitions for reusable ICP-MS/OES laboratory setups."""

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple, Union

from ..calibration import VALID_WEIGHTINGS
from ..models import Batch, Sample, SampleType, StandardMix
from .standards_mixes import get_standard_mix

if TYPE_CHECKING:
    from ..pipeline import Processor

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


def _canonical_level_str(level: float) -> str:
    """Formats an integer-valued float level as '1', otherwise preserves decimals."""
    return str(int(level)) if float(level).is_integer() else str(level)


def _natural_level_sort_key(key: str) -> Tuple[int, float, str]:
    """Sorts numeric level keys numerically first, then lexicographically."""
    stripped = key.strip()
    try:
        return (0, float(stripped), stripped.lower())
    except ValueError:
        return (1, 0.0, stripped.lower())


def _lookup_mix_stock(stock: Dict[str, float], analyte_name: str, element: str) -> Optional[float]:
    if analyte_name in stock:
        return float(stock[analyte_name])
    if element in stock:
        return float(stock[element])
    lower_map = {k.strip().lower(): float(v) for k, v in stock.items()}
    if analyte_name.strip().lower() in lower_map:
        return lower_map[analyte_name.strip().lower()]
    if element.strip().lower() in lower_map:
        return lower_map[element.strip().lower()]
    return None


def _compute_mix_conc(
    raw_val: float,
    stock_val: float,
    mode: Literal["nominal", "dilution"],
    ref_stock: float,
) -> float:
    if raw_val <= 0.0:
        return 0.0
    if mode == "dilution":
        return float((stock_val * 1000.0) / raw_val)
    return float(raw_val * (stock_val / ref_stock))


def _match_standards_to_level_keys(
    candidates: List[Tuple[int, Sample]],
    level_keys: List[str],
    zero_keys: List[str],
) -> Dict[str, str]:
    """4-tier standard inference cascade shared by ``calibration_mix`` and ``calibration_table``."""
    if not candidates or not level_keys:
        return {}
    key_by_lower: Dict[str, str] = {k.strip().lower(): k for k in level_keys}
    numeric_key_map: Dict[str, str] = {}
    for k in level_keys:
        stripped = k.strip()
        try:
            numeric_key_map[_canonical_level_str(float(stripped))] = k
        except ValueError:
            pass

    matches: Dict[str, str] = {}
    for _, sample in candidates:
        matched_key: Optional[str] = None

        # Tier 1: match sample.level
        if sample.level is not None:
            lvl_str = _canonical_level_str(float(sample.level))
            for variant in (lvl_str, f"level {lvl_str}", f"l{lvl_str}", f"s{lvl_str}"):
                if variant.lower() in key_by_lower:
                    matched_key = key_by_lower[variant.lower()]
                    break
            if matched_key is None and lvl_str in numeric_key_map:
                matched_key = numeric_key_map[lvl_str]

        # Tier 2: exact case-insensitive sample_id or sample_name
        if matched_key is None:
            for ident in (sample.sample_id, sample.sample_name):
                if ident:
                    low = ident.strip().lower()
                    if low in key_by_lower:
                        matched_key = key_by_lower[low]
                        break

        # Tier 3: blank -> all-zero key, or trailing digits -> numeric key
        if matched_key is None:
            if sample.sample_type == SampleType.BLANK and zero_keys:
                matched_key = sorted(zero_keys, key=_natural_level_sort_key)[0]
            else:
                for ident in (sample.sample_name, sample.sample_id):
                    if not ident:
                        continue
                    m_num = re.search(r"(\d+(?:\.\d+)?)\s*$", ident.strip())
                    if m_num:
                        canon = _canonical_level_str(float(m_num.group(1)))
                        if canon in numeric_key_map:
                            matched_key = numeric_key_map[canon]
                            break

        if matched_key is not None:
            matches[sample.sample_id] = matched_key

    # Tier 4: positional fallback only if Tiers 1–3 produced zero matches and counts align
    if not matches and len(candidates) == len(level_keys):
        sorted_cands = sorted(
            candidates,
            key=lambda pair: (float(pair[1].level) if pair[1].level is not None else float("inf"), pair[0]),
        )
        sorted_keys = sorted(level_keys, key=_natural_level_sort_key)
        for (_, sample), level_key in zip(sorted_cands, sorted_keys, strict=True):
            matches[sample.sample_id] = level_key

    return matches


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
    analyte_weightings: Dict[str, str] = field(default_factory=dict)
    default_loqs: Dict[str, float] = field(default_factory=dict)
    high_analytes: List[str] = field(default_factory=list)
    low_analytes: List[str] = field(default_factory=list)
    high_units: str = "mg/L"
    low_units: str = "ug/L"
    calibration_mix_name: Optional[str] = None
    calibration_mix_mode: Literal["nominal", "dilution"] = "nominal"
    calibration_mix_levels: Dict[str, float] = field(default_factory=dict)
    calibration_table: Dict[str, Dict[str, float]] = field(default_factory=dict)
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
        if self.calibration_mix_mode not in ("nominal", "dilution"):
            raise ValueError(
                f"Invalid calibration_mix_mode '{self.calibration_mix_mode}'. Expected 'nominal' or 'dilution'."
            )
        for lvl_key, lvl_val in self.calibration_mix_levels.items():
            if float(lvl_val) < 0.0:
                raise ValueError(f"calibration_mix level '{lvl_key}' must be >= 0.0 (got {lvl_val}).")
        for analyte, wt in self.analyte_weightings.items():
            if wt not in VALID_WEIGHTINGS:
                raise ValueError(
                    f"Invalid weighting '{wt}' for analyte '{analyte}'. Expected one of {VALID_WEIGHTINGS}."
                )
        for level_key, conc_map in self.calibration_table.items():
            for analyte, val in conc_map.items():
                fval = float(val)
                if fval < 0.0:
                    raise ValueError(
                        f"Calibration concentration for '{analyte}' at level '{level_key}' must be >= 0.0 (got {val})."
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

        if self.analyte_weightings:
            lines.extend(["", "[analyte_weightings]"])
            for k in sorted(self.analyte_weightings):
                lines.append(f"{_toml_key(k)} = {_toml_val(self.analyte_weightings[k])}")

        if self.default_loqs:
            lines.extend(["", "[default_loqs]"])
            for k in sorted(self.default_loqs):
                lines.append(f"{_toml_key(k)} = {_toml_val(float(self.default_loqs[k]))}")

        if self.high_analytes or self.low_analytes:
            lines.extend(["", "[analyte_groups]"])
            lines.append(f"high_analytes = {_toml_val(list(self.high_analytes))}")
            lines.append(f"low_analytes = {_toml_val(list(self.low_analytes))}")
            lines.append(f"high_units = {_toml_val(self.high_units)}")
            lines.append(f"low_units = {_toml_val(self.low_units)}")

        if self.calibration_mix_name:
            lines.extend(["", "[calibration_mix]"])
            lines.append(f"standard_mix = {_toml_val(self.calibration_mix_name)}")
            lines.append(f"mode = {_toml_val(self.calibration_mix_mode)}")
            if self.calibration_mix_levels:
                lines.extend(["", "[calibration_mix.levels]"])
                for lvl_key in sorted(self.calibration_mix_levels, key=_natural_level_sort_key):
                    lines.append(f"{_toml_key(lvl_key)} = {_toml_val(float(self.calibration_mix_levels[lvl_key]))}")

        if self.calibration_table:
            for level_key in sorted(self.calibration_table, key=_natural_level_sort_key):
                conc_map = self.calibration_table[level_key]
                if not conc_map:
                    continue
                lines.extend(["", f"[calibration_table.{_toml_key(level_key)}]"])
                for analyte in sorted(conc_map):
                    lines.append(f"{_toml_key(analyte)} = {_toml_val(float(conc_map[analyte]))}")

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
        wt_sec = raw.get("analyte_weightings", {})
        loqs_sec = raw.get("default_loqs", {})
        groups_sec = raw.get("analyte_groups", {})
        cal_mix_sec = raw.get("calibration_mix", {})
        cal_sec = raw.get("calibration_table", {})
        qc_sec = raw.get("qc_limits", {})
        mixes_sec = raw.get("standard_mixes", {})

        preferred_istd = {str(k): str(v) for k, v in istd_sec.items()} if isinstance(istd_sec, dict) else {}
        analyte_weightings = {str(k): str(v) for k, v in wt_sec.items()} if isinstance(wt_sec, dict) else {}
        default_loqs = {str(k): float(v) for k, v in loqs_sec.items()} if isinstance(loqs_sec, dict) else {}

        high_analytes: List[str] = []
        low_analytes: List[str] = []
        high_units = "mg/L"
        low_units = "ug/L"
        if isinstance(groups_sec, dict):
            raw_high = groups_sec.get("high_analytes", [])
            raw_low = groups_sec.get("low_analytes", [])
            if isinstance(raw_high, list):
                high_analytes = [str(a) for a in raw_high]
            if isinstance(raw_low, list):
                low_analytes = [str(a) for a in raw_low]
            high_units = str(groups_sec.get("high_units", "mg/L"))
            low_units = str(groups_sec.get("low_units", "ug/L"))

        calibration_mix_name: Optional[str] = None
        calibration_mix_mode: Literal["nominal", "dilution"] = "nominal"
        calibration_mix_levels: Dict[str, float] = {}
        if isinstance(cal_mix_sec, dict):
            raw_mix_name = cal_mix_sec.get("standard_mix")
            if raw_mix_name is not None and str(raw_mix_name).strip():
                calibration_mix_name = str(raw_mix_name).strip()
            raw_mode = str(cal_mix_sec.get("mode", "nominal")).strip().lower()
            calibration_mix_mode = "dilution" if raw_mode == "dilution" else "nominal"
            raw_lvls = cal_mix_sec.get("levels", {})
            if isinstance(raw_lvls, dict):
                calibration_mix_levels = {str(k): float(v) for k, v in raw_lvls.items()}

        calibration_table: Dict[str, Dict[str, float]] = {}
        if isinstance(cal_sec, dict):
            for lvl_key, lvl_raw in cal_sec.items():
                if not isinstance(lvl_raw, dict):
                    raise ValueError(f"[calibration_table.{lvl_key}] must be a TOML table.")
                calibration_table[str(lvl_key)] = {str(a): float(v) for a, v in lvl_raw.items()}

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
            analyte_weightings=analyte_weightings,
            default_loqs=default_loqs,
            high_analytes=high_analytes,
            low_analytes=low_analytes,
            high_units=high_units,
            low_units=low_units,
            calibration_mix_name=calibration_mix_name,
            calibration_mix_mode=calibration_mix_mode,
            calibration_mix_levels=calibration_mix_levels,
            calibration_table=calibration_table,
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

    def apply_calibration_table(self, batch: Batch, *, overwrite: bool = False) -> Dict[str, str]:
        """
        Applies ``calibration_mix`` (if configured) expanded across **all** analytes present in ``batch``,
        then overlays ``calibration_table`` entries (manual additions/tweaks or standalone table).

        Uses a 4-tier inference cascade:
        1. ``sample.level`` (canonical number, ``Level <n>``, ``L<n>``, ``S<n>``).
        2. Exact case-insensitive match of ``sample_id`` or ``sample_name``.
        3. Blank sample matching an all-zero level key, or trailing digits matching a numeric key.
        4. Positional fallback when Tiers 1–3 find zero matches and standard count equals profile key count.

        Returns ``{sample_id: matched_level_key}``.
        """
        if not self.calibration_mix_name and not self.calibration_table:
            return {}

        candidates = [
            (idx, s)
            for idx, s in enumerate(batch.samples)
            if not s.excluded and s.sample_type in (SampleType.BLANK, SampleType.STANDARD)
        ]
        if not candidates:
            return {}

        # Snapshot pre-existing values so overwrite=False protects CAL.xlsx while letting
        # calibration_table overlay calibration_mix from the same profile.
        preexisting = {(s.sample_id, a) for _, s in candidates for a in s.known_concentrations}
        quant_analytes = [(name, a) for name, a in batch.analytes.items() if not a.is_internal_standard]
        matches: Dict[str, str] = {}

        # Pass 1: expand hybrid StandardMix across all analytes present in batch
        if self.calibration_mix_name and self.calibration_mix_levels:
            mix = get_standard_mix(self.calibration_mix_name, custom_mixes=self.standard_mixes)
            if mix is not None:
                mix_zero_keys = [k for k, v in self.calibration_mix_levels.items() if float(v) == 0.0]
                mix_matches = _match_standards_to_level_keys(
                    candidates, list(self.calibration_mix_levels.keys()), mix_zero_keys
                )
                ref_stock = 1.0
                if self.calibration_mix_mode == "nominal" and mix.reference_element:
                    found_ref = _lookup_mix_stock(
                        mix.stock_concentrations, mix.reference_element, mix.reference_element
                    )
                    if found_ref is not None and found_ref > 0.0:
                        ref_stock = found_ref
                for _, sample in candidates:
                    lvl_key_opt = mix_matches.get(sample.sample_id)
                    if lvl_key_opt is None:
                        continue
                    matches[sample.sample_id] = lvl_key_opt
                    raw_val = float(self.calibration_mix_levels[lvl_key_opt])
                    for analyte_name, analyte in quant_analytes:
                        if not overwrite and (sample.sample_id, analyte_name) in preexisting:
                            continue
                        stock_val = _lookup_mix_stock(mix.stock_concentrations, analyte_name, analyte.element)
                        if stock_val is None:
                            continue
                        sample.known_concentrations[analyte_name] = _compute_mix_conc(
                            raw_val, stock_val, self.calibration_mix_mode, ref_stock
                        )

        # Pass 2: overlay explicit calibration_table entries (standalone or mix additions/overrides)
        if self.calibration_table:
            table_zero_keys = [
                k
                for k, conc_map in self.calibration_table.items()
                if conc_map and all(float(v) == 0.0 for v in conc_map.values())
            ]
            table_matches = _match_standards_to_level_keys(
                candidates, list(self.calibration_table.keys()), table_zero_keys
            )
            matches.update(table_matches)
            for _, sample in candidates:
                level_key_opt = table_matches.get(sample.sample_id)
                if level_key_opt is None:
                    continue
                conc_map = self.calibration_table[level_key_opt]
                lower_conc_map = {k.strip().lower(): float(v) for k, v in conc_map.items()}
                for analyte_name, analyte in quant_analytes:
                    if not overwrite and (sample.sample_id, analyte_name) in preexisting:
                        continue
                    val: Optional[float] = None
                    if analyte_name in conc_map:
                        val = float(conc_map[analyte_name])
                    elif analyte_name.strip().lower() in lower_conc_map:
                        val = lower_conc_map[analyte_name.strip().lower()]
                    elif analyte.element.strip().lower() in lower_conc_map:
                        val = lower_conc_map[analyte.element.strip().lower()]
                    if val is not None:
                        sample.known_concentrations[analyte_name] = val

        return matches

    def apply_to_batch(self, batch: Batch, *, overwrite_calibration: bool = False) -> Dict[str, str]:
        """Applies ISTD preferences, per-analyte weightings, and calibration table to ``batch``."""
        self.apply_istd_preferences(batch)
        for analyte_name, wt in self.analyte_weightings.items():
            if analyte_name in batch.analytes and analyte_name not in batch.analyte_weightings:
                batch.analyte_weightings[analyte_name] = wt
            elif analyte_name not in batch.analyte_weightings:
                for a_name, analyte in batch.analytes.items():
                    if (
                        not analyte.is_internal_standard
                        and analyte.element.lower() == analyte_name.lower()
                        and a_name not in batch.analyte_weightings
                    ):
                        batch.analyte_weightings[a_name] = wt
        return self.apply_calibration_table(batch, overwrite=overwrite_calibration)

    @classmethod
    def from_batch(
        cls,
        batch: Batch,
        processor: Optional["Processor"] = None,
        *,
        name: str,
        short_name: Optional[str] = None,
        logo_path: Optional[str] = None,
        instrument_loqs: Optional[Dict[str, float]] = None,
        qc_limits: Optional[QCLimits] = None,
        standard_mixes: Optional[Dict[str, StandardMix]] = None,
        standard_mix_name: Optional[str] = None,
        standard_mix_mode: Literal["nominal", "dilution"] = "nominal",
        standard_mix_levels: Optional[Dict[str, float]] = None,
        high_analytes: Optional[List[str]] = None,
        low_analytes: Optional[List[str]] = None,
        high_units: str = "mg/L",
        low_units: str = "ug/L",
        include_istd: bool = True,
        key_istd_by_element: bool = False,
        key_calibration_by_element: bool = True,
        include_analyte_weightings: bool = True,
        include_loqs: bool = True,
        include_calibration_table: bool = True,
        include_analyte_groups: bool = True,
    ) -> "LabProfile":
        """Snapshots a configured ``Batch`` (and optional ``Processor``) into a reusable ``LabProfile``."""
        preferred_istd: Dict[str, str] = {}
        if include_istd:
            for analyte_name, is_name in batch.analyte_to_is.items():
                if key_istd_by_element and analyte_name in batch.analytes:
                    key = batch.analytes[analyte_name].element
                    target_val = batch.analytes[is_name].element if is_name in batch.analytes else is_name
                    preferred_istd[key] = target_val
                else:
                    preferred_istd[analyte_name] = is_name

        default_weighting = processor.weighting if processor is not None else "blank_offset"
        analyte_weightings = dict(batch.analyte_weightings) if include_analyte_weightings else {}
        default_loqs = {str(k): float(v) for k, v in (instrument_loqs or {}).items()} if include_loqs else {}

        cal_mix_name_out: Optional[str] = None
        cal_mix_levels_out: Dict[str, float] = {}
        cal_table: Dict[str, Dict[str, float]] = {}
        if include_calibration_table:
            quant_analytes = {a_name: a for a_name, a in batch.analytes.items() if not a.is_internal_standard}
            quant_names = set(quant_analytes.keys())
            elem_counts: Dict[str, int] = {}
            for a in quant_analytes.values():
                el_low = a.element.strip().lower()
                elem_counts[el_low] = elem_counts.get(el_low, 0) + 1

            def _cal_key(analyte_name: str) -> str:
                if key_calibration_by_element and analyte_name in quant_analytes:
                    el = quant_analytes[analyte_name].element
                    if elem_counts.get(el.strip().lower(), 0) == 1:
                        return el
                return analyte_name

            std_samples = [
                s
                for s in batch.samples
                if not s.excluded
                and s.sample_type in (SampleType.BLANK, SampleType.STANDARD)
                and any(k in quant_names for k in s.known_concentrations)
            ]
            level_counts: Dict[str, int] = {}
            for s in std_samples:
                if s.level is not None:
                    lk = _canonical_level_str(float(s.level))
                    level_counts[lk] = level_counts.get(lk, 0) + 1

            mix_obj: Optional[StandardMix] = None
            ref_stock = 1.0
            if standard_mix_name and standard_mix_levels:
                mix_obj = get_standard_mix(standard_mix_name, custom_mixes=standard_mixes)
                if mix_obj is not None and standard_mix_mode == "nominal" and mix_obj.reference_element:
                    found_ref = _lookup_mix_stock(
                        mix_obj.stock_concentrations, mix_obj.reference_element, mix_obj.reference_element
                    )
                    if found_ref is not None and found_ref > 0.0:
                        ref_stock = found_ref

            for s in std_samples:
                conc_map = {
                    k: float(v) for k, v in s.known_concentrations.items() if (k in quant_names or not quant_names)
                }
                if not conc_map:
                    continue
                if s.level is not None:
                    lk = _canonical_level_str(float(s.level))
                    level_key = lk if level_counts.get(lk, 0) == 1 else s.sample_id
                else:
                    level_key = s.sample_id

                # Match this standard back to standard_mix_levels if using hybrid mode
                matched_mix_val: Optional[float] = None
                if mix_obj is not None and standard_mix_levels:
                    for cand_id in (s.sample_id, s.sample_name or "", level_key):
                        if cand_id and cand_id in standard_mix_levels:
                            matched_mix_val = float(standard_mix_levels[cand_id])
                            break
                    if matched_mix_val is not None:
                        cal_mix_levels_out[level_key] = matched_mix_val

                overrides: Dict[str, float] = {}
                for a_name, actual_val in conc_map.items():
                    if mix_obj is not None and matched_mix_val is not None and a_name in quant_analytes:
                        stock_val = _lookup_mix_stock(
                            mix_obj.stock_concentrations, a_name, quant_analytes[a_name].element
                        )
                        if stock_val is not None:
                            expected = _compute_mix_conc(matched_mix_val, stock_val, standard_mix_mode, ref_stock)
                            if math.isclose(actual_val, expected, rel_tol=1e-6, abs_tol=1e-9):
                                continue
                    overrides[_cal_key(a_name)] = actual_val
                if overrides:
                    cal_table[level_key] = overrides

            if mix_obj is not None and cal_mix_levels_out:
                cal_mix_name_out = standard_mix_name

        return cls(
            name=name,
            short_name=short_name,
            logo_path=logo_path,
            default_weighting=default_weighting,
            preferred_istd_map=preferred_istd,
            analyte_weightings=analyte_weightings,
            default_loqs=default_loqs,
            high_analytes=list(high_analytes or []) if include_analyte_groups else [],
            low_analytes=list(low_analytes or []) if include_analyte_groups else [],
            high_units=high_units,
            low_units=low_units,
            calibration_mix_name=cal_mix_name_out,
            calibration_mix_mode=standard_mix_mode,
            calibration_mix_levels=cal_mix_levels_out,
            calibration_table=cal_table,
            qc_limits=qc_limits if qc_limits is not None else QCLimits(),
            standard_mixes=dict(standard_mixes or {}),
        )
