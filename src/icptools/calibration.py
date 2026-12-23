from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .models import Batch, SampleType

VALID_WEIGHTINGS: Tuple[str, ...] = ("none", "blank_offset", "1/x", "1/x^2")


class CalibrationModel:
    """
    Handles unweighted and weighted linear calibration for a single analyte.

    Variance weighting modes minimizing ``sum(W_i * (y_i - (m * x_i + b))^2)``:
    - ``"none"``: Ordinary least squares (``W_i = 1``).
    - ``"blank_offset"``: Intercept anchored at mean blank response (``x == 0``).
    - ``"1/x"``: Variance weighting ``W_i = 1 / max(x_i, x_floor)``.
    - ``"1/x^2"``: Variance weighting ``W_i = 1 / max(x_i, x_floor)^2``.
    """

    def __init__(self, analyte_name: str, batch: Batch, weighting: str = "none"):
        if weighting not in VALID_WEIGHTINGS:
            raise ValueError(f"Invalid weighting '{weighting}'. Expected one of {VALID_WEIGHTINGS}.")
        self.analyte_name = analyte_name
        self.batch = batch
        self.weighting = weighting
        self.slope = 0.0
        self.intercept = 0.0
        self.r_squared = 0.0
        self.fit_successful = False

        # Diagnostics & metadata
        self.x_floor: float = 1.0
        self.n_points: int = 0
        self.min_std_conc: float = 0.0
        self.max_std_conc: float = 0.0
        self.standard_ids: List[str] = []
        self.x_values: List[float] = []
        self.y_values: List[float] = []
        self.weights: List[float] = []
        self.residuals: List[float] = []
        self.back_calc_concs: List[float] = []
        self.pct_re: Dict[str, Optional[float]] = {}
        self.see: float = 0.0
        self.bec: Optional[float] = None

    def fit(self) -> None:
        """Fits the calibration curve using the active standard samples in the batch."""
        standard_ids = self.batch.analyte_calibration_standards.get(self.analyte_name)
        excluded_pts = getattr(self.batch, "excluded_cal_points", {}).get(self.analyte_name, [])

        ids: List[str] = []
        x_list: List[float] = []
        y_list: List[float] = []

        for sample in self.batch.samples:
            if getattr(sample, "excluded", False):
                continue

            if excluded_pts and (
                sample.sample_id in excluded_pts
                or (sample.sample_name is not None and sample.sample_name in excluded_pts)
                or (sample.data_file is not None and sample.data_file in excluded_pts)
            ):
                continue

            if standard_ids is not None:
                is_match = (
                    sample.sample_id in standard_ids
                    or (sample.sample_name is not None and sample.sample_name in standard_ids)
                    or (sample.data_file is not None and sample.data_file in standard_ids)
                )
                if not is_match:
                    continue
            else:
                if sample.sample_type not in (SampleType.STANDARD, SampleType.BLANK):
                    continue

            if (
                self.analyte_name in sample.known_concentrations
                and self.analyte_name in sample.is_corrected_intensities
            ):
                ids.append(sample.sample_id)
                x_list.append(float(sample.known_concentrations[self.analyte_name]))
                y_list.append(float(sample.is_corrected_intensities[self.analyte_name]))

        if len(x_list) < 2:
            return

        x = np.array(x_list, dtype=float)
        y = np.array(y_list, dtype=float)
        pos_x = x[x > 0.0]
        self.x_floor = float(np.min(pos_x)) if len(pos_x) > 0 else 1.0

        if self.weighting == "blank_offset":
            zero_indices = np.where(x == 0.0)[0]
            if len(zero_indices) > 0:
                self.intercept = float(np.mean(y[zero_indices]))
            else:
                coeffs = np.polyfit(x, y, deg=1)
                self.intercept = float(coeffs[1])
            denom = float(np.sum(x**2))
            if denom <= 0.0:
                return
            self.slope = float(np.sum(x * (y - self.intercept)) / denom)
            w_var = np.ones_like(x)
        elif self.weighting in ("1/x", "1/x^2"):
            x_eff = np.maximum(x, self.x_floor)
            w_var = (1.0 / x_eff) if self.weighting == "1/x" else (1.0 / (x_eff**2))
            sw = float(np.sum(w_var))
            swx = float(np.sum(w_var * x))
            swy = float(np.sum(w_var * y))
            swxx = float(np.sum(w_var * x * x))
            swxy = float(np.sum(w_var * x * y))
            denom = sw * swxx - swx * swx
            if denom == 0.0:
                return
            self.slope = float((sw * swxy - swx * swy) / denom)
            self.intercept = float((swy - self.slope * swx) / sw)
        else:
            coeffs = np.polyfit(x, y, deg=1)
            self.slope = float(coeffs[0])
            self.intercept = float(coeffs[1])
            w_var = np.ones_like(x)

        y_fit = self.slope * x + self.intercept
        residuals = y - y_fit
        ss_res = float(np.sum(residuals**2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        self.r_squared = float(1.0 - (ss_res / ss_tot)) if ss_tot > 0.0 else 0.0

        self.n_points = len(x_list)
        self.min_std_conc = float(np.min(pos_x)) if len(pos_x) > 0 else 0.0
        self.max_std_conc = float(np.max(x))
        self.standard_ids = ids
        self.x_values = [float(v) for v in x]
        self.y_values = [float(v) for v in y]
        self.weights = [float(v) for v in w_var]
        self.residuals = [float(v) for v in residuals]
        self.see = float(np.sqrt(ss_res / (self.n_points - 2))) if self.n_points > 2 else 0.0
        self.bec = float(self.intercept / self.slope) if self.slope > 0.0 else None

        self.fit_successful = True
        self.back_calc_concs = [self.calculate_concentration(float(yi)) for yi in y]
        self.pct_re = {}
        for sid, c_nom, c_calc in zip(ids, self.x_values, self.back_calc_concs, strict=True):
            if c_nom > 0.0:
                self.pct_re[sid] = float(((c_calc - c_nom) / c_nom) * 100.0)
            else:
                self.pct_re[sid] = None

    def calculate_concentration(self, is_corrected_intensity: float) -> float:
        """Converts an IS-corrected intensity back to an instrument concentration."""
        if not self.fit_successful or self.slope == 0:
            return float("nan")
        return float((is_corrected_intensity - self.intercept) / self.slope)


def estimate_instrumental_lod_loq(
    batch: Batch,
    processor: Any,
    analyte_name: str,
    lod_multiplier: float = 3.0,
    loq_multiplier: float = 10.0,
) -> Tuple[Optional[float], Optional[float]]:
    """
    Estimates instrumental LoD and LoQ (in ug/L) from replicate calibration blanks:
    ``LoD = lod_multiplier * s_blk / slope``, ``LoQ = loq_multiplier * s_blk / slope``.

    Returns ``(None, None)`` if fewer than 2 non-excluded blank replicates are available,
    the calibration fit failed, or the calibration slope is non-positive.
    """
    model: Optional[CalibrationModel] = getattr(processor, "calibration_models", {}).get(analyte_name)
    if model is None or not model.fit_successful or model.slope <= 0.0:
        return None, None

    blank_vals = [
        float(s.is_corrected_intensities[analyte_name])
        for s in batch.samples
        if s.sample_type == SampleType.BLANK
        and not getattr(s, "excluded", False)
        and analyte_name in s.is_corrected_intensities
    ]
    if len(blank_vals) < 2:
        return None, None

    sigma_blk = float(np.std(blank_vals, ddof=1))
    lod = float((lod_multiplier * sigma_blk) / model.slope)
    loq = float((loq_multiplier * sigma_blk) / model.slope)
    return lod, loq
