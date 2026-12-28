"""
Generic multi-vendor CSV/TSV/Excel ingestion helpers (ICP-MS & ICP-OES).
Supports in-memory bytes/streams for local and Pyodide/WASM workbench execution.
"""

import csv
import io
import re
import warnings
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Literal, Optional, Tuple, Union

import pandas as pd

from ..models import Analyte, Batch, Sample, SampleType

FileSource = Union[str, Path, bytes, BinaryIO]

_EXCEL_EXTS = {".xlsx", ".xls", ".xlsm"}
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0"

_SAMPLE_COL_SYNONYMS = (
    "sample label",
    "sample name",
    "sample id",
    "sample_id",
    "sample",
    "muestra",
    "identifier",
    "label",
    "name",
    "id",
)
_TYPE_COL_SYNONYMS = ("type", "sample type", "sample_type", "tipo", "tipo muestra")
_DILUTION_COL_SYNONYMS = ("dilution", "dilution factor", "total dil.", "dil. factor", "dil", "df", "factor dilucion")
_LEVEL_COL_SYNONYMS = ("level", "cal level", "std level", "nivel")
_COMMENT_COL_SYNONYMS = ("comment", "comments", "notes", "comentario")
_ANALYTE_LABEL_COL_SYNONYMS = (
    "element label",
    "analyte label",
    "element",
    "analyte",
    "wavelength",
    "line",
    "isotope",
    "analito",
    "elemento",
)
_INTENSITY_COL_SYNONYMS = (
    "net intensity",
    "mean intensity",
    "intensity (c/s)",
    "intensity",
    "cps",
    "counts",
    "signal",
    "intensidad",
)
_RSD_COL_SYNONYMS = ("%rsd", "% rsd", "rsd (%)", "cps rsd", "int rsd", "rsd")
_VIEW_COL_SYNONYMS = ("view mode", "viewing mode", "plasma view", "view", "gas mode", "mode")
_ACQ_COL_SYNONYMS = (
    "acq. date-time",
    "acq datetime",
    "acquisition time",
    "date-time",
    "datetime",
    "timestamp",
    "fecha",
)

_ELEMENT_SYMBOLS = {
    "H",
    "He",
    "Li",
    "Be",
    "B",
    "C",
    "N",
    "O",
    "F",
    "Ne",
    "Na",
    "Mg",
    "Al",
    "Si",
    "P",
    "S",
    "Cl",
    "Ar",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Se",
    "Br",
    "Kr",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "I",
    "Xe",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Th",
    "U",
}


def _read_bytes_and_name(source: FileSource, filename: Optional[str] = None) -> Tuple[bytes, str]:
    """Reads bytes and resolves a filename hint from a path, bytes buffer, or stream."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        return path.read_bytes(), filename or path.name
    if isinstance(source, (bytes, bytearray)):
        return bytes(source), filename or ""
    pos = source.tell() if hasattr(source, "tell") else None
    data = source.read()
    if pos is not None and hasattr(source, "seek"):
        source.seek(pos)
    inferred_name = filename or str(getattr(source, "name", "") or "")
    return bytes(data), inferred_name


def _is_excel_payload(data: bytes, filename: str = "") -> bool:
    ext = Path(filename).suffix.lower() if filename else ""
    if ext in _EXCEL_EXTS:
        return True
    if ext in {".csv", ".tsv", ".txt"}:
        return False
    return data.startswith(_ZIP_MAGIC) or data.startswith(_OLE_MAGIC)


def list_excel_sheets(source: FileSource, filename: Optional[str] = None) -> List[str]:
    """Returns worksheet names for Excel payloads, or an empty list for CSV/TSV."""
    data, name = _read_bytes_and_name(source, filename=filename)
    if not _is_excel_payload(data, name):
        return []
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        xl = pd.ExcelFile(io.BytesIO(data))
    return [str(s) for s in xl.sheet_names]


def detect_delimiter(data: bytes) -> str:
    """Detects CSV/TSV field delimiter (',', ';', or '\\t') across leading non-empty lines."""
    text = data[:16384].decode("utf-8-sig", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    if not lines:
        return ","
    candidates = [",", ";", "\t"]
    best_delim = ","
    best_score = -1.0
    for delim in candidates:
        counts = [ln.count(delim) for ln in lines]
        pos_counts = [c for c in counts if c > 0]
        if not pos_counts:
            continue
        consistency = len(pos_counts) / len(lines)
        avg_count = sum(pos_counts) / len(pos_counts)
        score = consistency * avg_count
        if score > best_score:
            best_score = score
            best_delim = delim
    return best_delim


def detect_header_row(
    data: bytes,
    filename: str = "",
    sheet_name: Union[int, str] = 0,
    delimiter: Optional[str] = None,
) -> int:
    """Scans the first 15 rows to locate a header line containing sample/analyte keywords."""
    rows: List[List[str]] = []
    if _is_excel_payload(data, filename):
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            preview = pd.read_excel(io.BytesIO(data), sheet_name=sheet_name, header=None, nrows=15)
        for r_idx in range(len(preview)):
            rows.append([str(v).strip() for v in preview.iloc[r_idx].tolist() if pd.notna(v) and str(v).strip()])
    else:
        sep = delimiter or detect_delimiter(data)
        text = data.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text), delimiter=sep)
        for r_idx, row in enumerate(reader):
            if r_idx >= 15:
                break
            rows.append([c.strip() for c in row if c.strip()])

    keywords = set(_SAMPLE_COL_SYNONYMS) | set(_TYPE_COL_SYNONYMS) | {"cps", "intensity", "analyte", "conc"}
    best_row = 0
    best_score = -1
    for r_idx, raw_cells in enumerate(rows):
        cells = [c.lower() for c in raw_cells]
        if not cells:
            continue
        score = sum(1 for c in cells if c in keywords or any(k in c for k in ("sample", "muestra", "cps")))
        score += sum(1 for c in cells if _parse_generic_analyte_header(c) is not None)
        if score > best_score:
            best_score = score
            best_row = r_idx
    return best_row


def read_raw_table(
    source: FileSource,
    *,
    filename: Optional[str] = None,
    sheet_name: Union[int, str] = 0,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
) -> pd.DataFrame:
    """Reads a CSV/TSV/Excel file or bytes payload into a raw DataFrame."""
    data, name = _read_bytes_and_name(source, filename=filename)
    if _is_excel_payload(data, name):
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            return pd.read_excel(io.BytesIO(data), sheet_name=sheet_name, header=header_row)
    sep = delimiter or detect_delimiter(data)
    return pd.read_csv(io.BytesIO(data), sep=sep, header=header_row, decimal=decimal, engine="python")


def _column_has_numeric_data(series: pd.Series, decimal: str = ".") -> bool:
    """Returns True if ``series`` contains at least one parseable numeric value."""
    for val in series.dropna().head(25):
        try:
            if isinstance(val, str):
                txt = val.strip()
                if not txt:
                    continue
                float(txt.replace(",", ".") if decimal == "," else txt)
            else:
                float(val)
            return True
        except (ValueError, TypeError):
            continue
    return False


def _parse_generic_analyte_header(
    col_str: str,
    *,
    allow_bare_element: bool = False,
) -> Optional[Tuple[str, str, int, bool, Optional[str]]]:
    """
    Parses generic ICP-MS isotope headers ('52 Cr [He]', 'Cr52', '208Pb', 'Pb 208', 'Rh103 (ISTD)')
    and ICP-OES wavelength headers ('Fe 238.204', 'Ca 317.933 nm'). When ``allow_bare_element=True``,
    also accepts bare periodic-table symbols ('Cr', 'Fe', 'Rh (ISTD)').
    Returns (name, element, mass, is_istd, gas_mode) or None.
    """
    raw = str(col_str).strip()
    if not raw:
        return None
    is_istd = bool(re.search(r"\bISTD\b|\bIS\b", raw, re.IGNORECASE))
    gas_match = re.search(r"\[\s*(.*?)\s*\]", raw)
    gas_mode = gas_match.group(1).strip() if gas_match else None

    cleaned = re.sub(r"\(.*?\)", "", raw)
    cleaned = re.sub(r"\[.*?\]", "", cleaned)
    cleaned = re.sub(r"\b(?:cps|nm|counts|int(?:ensity)?|mean)\b", "", cleaned, flags=re.IGNORECASE).strip()

    # 1. Isotope: mass first (e.g. '52 Cr', '208Pb')
    m_mass_first = re.match(r"^(\d{1,3})\s*[-_]?\s*([A-Za-z]{1,2})$", cleaned)
    if m_mass_first:
        mass = int(m_mass_first.group(1))
        elem = m_mass_first.group(2).capitalize()
        if elem in _ELEMENT_SYMBOLS and 1 <= mass <= 260:
            return f"{elem}{mass}", elem, mass, is_istd, gas_mode

    # 2. ICP-OES wavelength (e.g. 'Fe 238.204', 'Ca_317.933')
    m_wl = re.match(r"^([A-Za-z]{1,2})\s*[-_]?\s*(\d{3,4}\.\d+)$", cleaned)
    if m_wl:
        elem = m_wl.group(1).capitalize()
        wl = m_wl.group(2)
        if elem in _ELEMENT_SYMBOLS:
            return f"{elem}_{wl}", elem, 0, is_istd, gas_mode

    # 3. Isotope: element first (e.g. 'Cr52', 'Pb 208', 'Cd-111')
    m_elem_first = re.match(r"^([A-Za-z]{1,2})\s*[-_]?\s*(\d{1,3})$", cleaned)
    if m_elem_first:
        elem = m_elem_first.group(1).capitalize()
        mass = int(m_elem_first.group(2))
        if elem in _ELEMENT_SYMBOLS and 1 <= mass <= 260:
            return f"{elem}{mass}", elem, mass, is_istd, gas_mode

    # 4. Bare element symbol (only when caller confirms numeric column data or explicit role override)
    if allow_bare_element and re.match(r"^[A-Za-z]{1,2}$", cleaned):
        elem = cleaned.capitalize()
        if elem in _ELEMENT_SYMBOLS:
            return elem, elem, 0, is_istd, gas_mode

    return None


def is_long_format_table(df: pd.DataFrame, *, decimal: str = ".") -> bool:
    """
    Returns True when ``df`` is a long-format ICP-OES / ICP-MS table (one row per
    Sample × Element/Wavelength) rather than a wide-format matrix.
    """
    if df is None or df.empty or len(df.columns) < 3:
        return False
    cols = [str(c) for c in df.columns]
    sample_col = _match_column(cols, _SAMPLE_COL_SYNONYMS)
    analyte_col = _match_column(cols, _ANALYTE_LABEL_COL_SYNONYMS)
    intensity_col = _match_column(cols, _INTENSITY_COL_SYNONYMS)
    if not sample_col or not analyte_col or not intensity_col:
        return False
    if len({sample_col, analyte_col, intensity_col}) < 3:
        return False
    if not _column_has_numeric_data(df[intensity_col], decimal=decimal):
        return False

    meta_used = {
        c
        for c in (
            sample_col,
            analyte_col,
            intensity_col,
            _match_column(cols, _TYPE_COL_SYNONYMS),
            _match_column(cols, _LEVEL_COL_SYNONYMS),
            _match_column(cols, _DILUTION_COL_SYNONYMS),
            _match_column(cols, _COMMENT_COL_SYNONYMS),
            _match_column(cols, _RSD_COL_SYNONYMS),
            _match_column(cols, _VIEW_COL_SYNONYMS),
            _match_column(cols, _ACQ_COL_SYNONYMS),
        )
        if c is not None
    }
    wide_hits = sum(
        1
        for col_name in cols
        if col_name not in meta_used
        and _parse_generic_analyte_header(
            col_name, allow_bare_element=_column_has_numeric_data(df[col_name], decimal=decimal)
        )
        is not None
    )
    return wide_hits == 0


def infer_generic_column_mapping(df: pd.DataFrame, *, decimal: str = ".") -> Dict[str, Any]:
    """
    Infers metadata columns, analyte columns, internal standard columns, and table layout
    (``"wide"`` or ``"long"``) from a raw DataFrame.
    Bare element symbols (e.g., ``Cr``, ``Rh``) are matched only when column values are numeric.
    """
    cols = [str(c) for c in df.columns]
    sample_col = _match_column(cols, _SAMPLE_COL_SYNONYMS)
    type_col = _match_column(cols, _TYPE_COL_SYNONYMS)
    level_col = _match_column(cols, _LEVEL_COL_SYNONYMS)
    dilution_col = _match_column(cols, _DILUTION_COL_SYNONYMS)
    comment_col = _match_column(cols, _COMMENT_COL_SYNONYMS)
    layout = "long" if is_long_format_table(df, decimal=decimal) else "wide"

    meta_used = {c for c in (sample_col, type_col, level_col, dilution_col, comment_col) if c is not None}
    analyte_cols: List[str] = []
    istd_cols: List[str] = []
    if layout == "wide":
        for col_name in cols:
            if col_name in meta_used:
                continue
            series = df[col_name]
            has_num = _column_has_numeric_data(series, decimal=decimal)
            parsed = _parse_generic_analyte_header(col_name, allow_bare_element=has_num)
            if parsed is None:
                continue
            if parsed[3]:
                istd_cols.append(col_name)
            else:
                analyte_cols.append(col_name)

    return {
        "layout": layout,
        "sample_col": sample_col,
        "type_col": type_col,
        "level_col": level_col,
        "dilution_col": dilution_col,
        "comment_col": comment_col,
        "analyte_cols": analyte_cols,
        "istd_cols": istd_cols,
    }


def _match_column(columns: List[str], synonyms: Tuple[str, ...]) -> Optional[str]:
    lower_map = {str(c).strip().lower(): c for c in columns}
    for syn in synonyms:
        if syn in lower_map:
            return lower_map[syn]
    for col in columns:
        low = str(col).strip().lower()
        if any(syn in low for syn in synonyms if len(syn) >= 4):
            return col
    return None


def _classify_sample_type(raw_type: Optional[str]) -> SampleType:
    if not raw_type:
        return SampleType.UNKNOWN
    txt = str(raw_type).strip().lower()
    if not txt or txt == "nan":
        return SampleType.UNKNOWN
    if any(k in txt for k in ("mblk", "method blank", "blanco met", "blanco dig")):
        return SampleType.METHOD_BLANK
    if any(k in txt for k in ("calblk", "blk", "blank", "blanco")):
        return SampleType.BLANK
    if any(k in txt for k in ("calstd", "std", "standard", "estandar", "estándar")):
        return SampleType.STANDARD
    if any(k in txt for k in ("ccv", "icv", "crm", "qc", "check")):
        return SampleType.QC
    if any(k in txt for k in ("dup", "duplicate", "duplicado")):
        return SampleType.DUPLICATE
    if any(k in txt for k in ("spike", "ms", "matrix spike")):
        return SampleType.SPIKE
    return SampleType.UNKNOWN


def _to_float_safe(raw_val: Any, decimal: str = ".") -> Optional[float]:
    if raw_val is None or pd.isna(raw_val):
        return None
    try:
        if isinstance(raw_val, str):
            txt = raw_val.strip()
            if not txt:
                return None
            return float(txt.replace(",", ".") if decimal == "," else txt)
        return float(raw_val)
    except (ValueError, TypeError):
        return None


def _format_acq_dt(raw_dt: Any) -> Optional[str]:
    if raw_dt is None or pd.isna(raw_dt):
        return None
    if hasattr(raw_dt, "isoformat"):
        try:
            return str(raw_dt.isoformat(sep=" ", timespec="seconds"))
        except TypeError:
            return str(raw_dt.isoformat())
    txt = str(raw_dt).strip()
    return txt if txt and txt.lower() != "nan" else None


def _pair_istds(
    batch: Batch,
    quant_analytes: List[Analyte],
    istd_analytes: List[Analyte],
    is_mapping: Optional[Dict[str, str]] = None,
) -> None:
    for analyte in quant_analytes:
        if is_mapping:
            target = is_mapping.get(analyte.name) or is_mapping.get(analyte.element)
            if target and target in batch.analytes:
                batch.analyte_to_is[analyte.name] = target
                continue
        if istd_analytes:
            same_gas = (
                [i for i in istd_analytes if i.gas_mode and i.gas_mode.lower() == analyte.gas_mode.lower()]
                if analyte.gas_mode
                else []
            )
            candidates = same_gas if same_gas else istd_analytes
            if analyte.mass > 0:
                mass_istds = [i for i in candidates if i.mass > 0]
                if mass_istds:
                    nearest = min(mass_istds, key=lambda a: abs(a.mass - analyte.mass))
                    batch.analyte_to_is[analyte.name] = nearest.name
                    continue
            batch.analyte_to_is[analyte.name] = candidates[0].name


def _parse_long_format_counts(
    df: pd.DataFrame,
    *,
    batch_name: str,
    decimal: str = ".",
    sample_col: Optional[str] = None,
    type_col: Optional[str] = None,
    dilution_col: Optional[str] = None,
    level_col: Optional[str] = None,
    comment_col: Optional[str] = None,
    is_mapping: Optional[Dict[str, str]] = None,
) -> Batch:
    """Pivots a long-format ICP-OES/MS table (Sample × Element/Wavelength rows) into a Batch."""
    cols = [str(c) for c in df.columns]
    s_col = sample_col or _match_column(cols, _SAMPLE_COL_SYNONYMS)
    a_col = _match_column(cols, _ANALYTE_LABEL_COL_SYNONYMS)
    i_col = _match_column(cols, _INTENSITY_COL_SYNONYMS)
    if not s_col or not a_col or not i_col:
        raise ValueError(
            f"Long-format table requires sample, analyte/element, and intensity columns. Available columns: {cols}"
        )

    t_col = type_col or _match_column(cols, _TYPE_COL_SYNONYMS)
    d_col = dilution_col or _match_column(cols, _DILUTION_COL_SYNONYMS)
    l_col = level_col or _match_column(cols, _LEVEL_COL_SYNONYMS)
    c_col = comment_col or _match_column(cols, _COMMENT_COL_SYNONYMS)
    rsd_col = _match_column(cols, _RSD_COL_SYNONYMS)
    view_col = _match_column(cols, _VIEW_COL_SYNONYMS)
    acq_col = _match_column(cols, _ACQ_COL_SYNONYMS)

    batch = Batch(name=batch_name)

    # First pass: collect distinct (raw_label, mode_txt) keys to disambiguate dual-view / multi-gas
    raw_keys: List[Tuple[str, Optional[str]]] = []
    seen_keys: set[Tuple[str, Optional[str]]] = set()
    base_to_modes: Dict[str, set[str]] = {}
    for _, row in df.iterrows():
        raw_lbl = row[a_col]
        if pd.isna(raw_lbl) or not str(raw_lbl).strip():
            continue
        lbl = str(raw_lbl).strip()
        mode_val = (
            str(row[view_col]).strip()
            if (view_col and pd.notna(row[view_col]) and str(row[view_col]).strip())
            else None
        )
        key = (lbl, mode_val)
        if key not in seen_keys:
            seen_keys.add(key)
            raw_keys.append(key)
        parsed = _parse_generic_analyte_header(lbl, allow_bare_element=True)
        base_nm = parsed[0] if parsed else re.sub(r"[^A-Za-z0-9._]+", "_", lbl).strip("_")
        if mode_val:
            base_to_modes.setdefault(base_nm, set()).add(mode_val)

    key_to_analyte_name: Dict[Tuple[str, Optional[str]], str] = {}
    istd_analytes: List[Analyte] = []
    quant_analytes: List[Analyte] = []
    for lbl, mode_val in raw_keys:
        parsed = _parse_generic_analyte_header(lbl, allow_bare_element=True)
        if parsed:
            base_nm, elem, mass, is_is, parsed_gas = parsed
        else:
            clean = re.sub(r"[^A-Za-z0-9._]+", "_", lbl).strip("_")
            base_nm, elem, mass, is_is, parsed_gas = clean, clean, 0, False, None

        view_mode: Optional[str] = None
        gas_mode: Optional[str] = parsed_gas
        if mode_val:
            if mode_val.lower() in ("axial", "radial", "dual"):
                view_mode = mode_val.capitalize()
            else:
                gas_mode = mode_val

        needs_mode_suffix = bool(mode_val and len(base_to_modes.get(base_nm, set())) > 1)
        clean_mode = re.sub(r"\s+", "", mode_val) if mode_val else ""
        final_name = f"{base_nm}_{clean_mode}" if (needs_mode_suffix and clean_mode) else base_nm
        if final_name in batch.analytes:
            suffix = 2
            while f"{final_name}_{suffix}" in batch.analytes:
                suffix += 1
            final_name = f"{final_name}_{suffix}"

        analyte = Analyte(
            name=final_name,
            element=elem,
            mass=mass,
            is_internal_standard=is_is,
            gas_mode=gas_mode,
            view_mode=view_mode,
            raw_name=f"{lbl} ({mode_val})" if mode_val else lbl,
        )
        batch.add_analyte(analyte)
        key_to_analyte_name[(lbl, mode_val)] = final_name
        if is_is:
            istd_analytes.append(analyte)
        else:
            quant_analytes.append(analyte)

    if not batch.analytes:
        raise ValueError(f"No analyte rows detected in long-format column '{a_col}'.")

    _pair_istds(batch, quant_analytes, istd_analytes, is_mapping=is_mapping)

    # Second pass: build Sample objects preserving sequence order (start new injection if analyte repeats)
    current_by_name: Dict[str, Sample] = {}
    occ_count: Dict[str, int] = {}
    for _, row in df.iterrows():
        raw_sid = row[s_col]
        raw_lbl = row[a_col]
        if pd.isna(raw_sid) or not str(raw_sid).strip() or pd.isna(raw_lbl) or not str(raw_lbl).strip():
            continue
        sname = str(raw_sid).strip()
        lbl = str(raw_lbl).strip()
        mode_val = (
            str(row[view_col]).strip()
            if (view_col and pd.notna(row[view_col]) and str(row[view_col]).strip())
            else None
        )
        aname = key_to_analyte_name.get((lbl, mode_val))
        if aname is None:
            continue

        sample = current_by_name.get(sname)
        if sample is None or aname in sample.raw_intensities:
            occ_count[sname] = occ_count.get(sname, 0) + 1
            sid = sname if occ_count[sname] == 1 else f"{sname}_{occ_count[sname]}"
            stype = _classify_sample_type(str(row[t_col]) if t_col and pd.notna(row[t_col]) else None)
            dil_val = _to_float_safe(row[d_col], decimal=decimal) if d_col else None
            dil_factor = dil_val if (dil_val is not None and dil_val > 0.0) else 1.0
            lvl_val = _to_float_safe(row[l_col], decimal=decimal) if l_col else None
            comment = str(row[c_col]).strip() if c_col and pd.notna(row[c_col]) else None
            acq_dt = _format_acq_dt(row[acq_col]) if acq_col else None
            sample = Sample(
                sample_id=sid,
                sample_type=stype,
                sample_name=sname,
                comment=comment,
                level=lvl_val,
                acq_datetime=acq_dt,
                dilution_factor=dil_factor,
            )
            batch.add_sample(sample)
            current_by_name[sname] = sample

        cps_val = _to_float_safe(row[i_col], decimal=decimal)
        sample.raw_intensities[aname] = max(0.0, cps_val if cps_val is not None else 0.0)
        if rsd_col:
            rsd_val = _to_float_safe(row[rsd_col], decimal=decimal)
            if rsd_val is not None:
                sample.raw_rsds[aname] = max(0.0, rsd_val)

    return batch


def parse_generic_counts(
    source: Union[FileSource, pd.DataFrame],
    *,
    filename: Optional[str] = None,
    sheet_name: Union[int, str] = 0,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
    batch_name: Optional[str] = None,
    sample_col: Optional[str] = None,
    type_col: Optional[str] = None,
    dilution_col: Optional[str] = None,
    level_col: Optional[str] = None,
    comment_col: Optional[str] = None,
    analyte_cols: Optional[List[str]] = None,
    istd_cols: Optional[List[str]] = None,
    is_mapping: Optional[Dict[str, str]] = None,
    layout: Literal["auto", "wide", "long"] = "auto",
) -> Batch:
    """
    Parses a vendor-neutral ICP-MS or ICP-OES CSV/TSV/Excel table (or DataFrame)
    into a Batch with automatic wide/long layout detection and optional column overrides.
    """
    resolved_name = filename or ""
    if isinstance(source, pd.DataFrame):
        df = source.copy()
    else:
        if isinstance(source, (str, Path)):
            resolved_name = filename or Path(source).name
        df = read_raw_table(
            source,
            filename=filename,
            sheet_name=sheet_name,
            header_row=header_row,
            delimiter=delimiter,
            decimal=decimal,
        )

    if df.empty:
        raise ValueError("Input table is empty.")

    cols = [str(c) for c in df.columns]
    df.columns = cols

    default_batch_name = batch_name or (Path(resolved_name).stem if resolved_name else "Generic_Batch")

    use_long = layout == "long" or (
        layout == "auto" and analyte_cols is None and istd_cols is None and is_long_format_table(df, decimal=decimal)
    )
    if use_long:
        return _parse_long_format_counts(
            df,
            batch_name=default_batch_name,
            decimal=decimal,
            sample_col=sample_col,
            type_col=type_col,
            dilution_col=dilution_col,
            level_col=level_col,
            comment_col=comment_col,
            is_mapping=is_mapping,
        )

    s_col = sample_col or _match_column(cols, _SAMPLE_COL_SYNONYMS)
    if not s_col or s_col not in df.columns:
        raise ValueError(f"Could not identify a sample name column. Available columns: {cols}")

    t_col = type_col or _match_column(cols, _TYPE_COL_SYNONYMS)
    d_col = dilution_col or _match_column(cols, _DILUTION_COL_SYNONYMS)
    l_col = level_col or _match_column(cols, _LEVEL_COL_SYNONYMS)
    c_col = comment_col or _match_column(cols, _COMMENT_COL_SYNONYMS)
    acq_col = _match_column(cols, _ACQ_COL_SYNONYMS)

    meta_used = {c for c in (s_col, t_col, d_col, l_col, c_col, acq_col) if c is not None}

    batch = Batch(name=default_batch_name)

    # Identify analytes and internal standards
    parsed_cols: List[Tuple[str, str, str, int, bool, Optional[str]]] = []
    if analyte_cols is not None or istd_cols is not None:
        explicit_analytes = list(analyte_cols or [])
        explicit_istds = set(istd_cols or [])
        ordered_cols = explicit_analytes + [c for c in (istd_cols or []) if c not in explicit_analytes]
        for col_name in ordered_cols:
            if col_name not in df.columns:
                continue
            parsed = _parse_generic_analyte_header(col_name, allow_bare_element=True)
            is_is = col_name in explicit_istds
            if parsed:
                name, elem, mass, _, gas = parsed
            else:
                clean = re.sub(r"[^A-Za-z0-9._]+", "_", col_name.strip()).strip("_")
                name, elem, mass, gas = clean, clean, 0, None
            parsed_cols.append((col_name, name, elem, mass, is_is, gas))
    else:
        for col_name in cols:
            if col_name in meta_used:
                continue
            has_num = _column_has_numeric_data(df[col_name], decimal=decimal)
            parsed = _parse_generic_analyte_header(col_name, allow_bare_element=has_num)
            if parsed:
                name, elem, mass, is_is, gas = parsed
                parsed_cols.append((col_name, name, elem, mass, is_is, gas))

    if not parsed_cols:
        raise ValueError(f"No analyte or internal standard columns detected. Available columns: {cols}")

    # Disambiguate colliding analyte names
    seen_names: Dict[str, int] = {}
    col_specs: List[Tuple[str, str, str, int, bool, Optional[str]]] = []
    for col_name, base_name, elem, mass, is_is, gas in parsed_cols:
        final_name = base_name
        if final_name in seen_names:
            seen_names[final_name] += 1
            final_name = f"{base_name}_{seen_names[final_name]}"
        else:
            seen_names[final_name] = 1
        col_specs.append((col_name, final_name, elem, mass, is_is, gas))

    istd_analytes: List[Analyte] = []
    quant_analytes: List[Analyte] = []
    for col_name, name, elem, mass, is_is, gas in col_specs:
        analyte = Analyte(
            name=name,
            element=elem,
            mass=mass,
            is_internal_standard=is_is,
            gas_mode=gas,
            raw_name=col_name,
        )
        batch.add_analyte(analyte)
        if is_is:
            istd_analytes.append(analyte)
        else:
            quant_analytes.append(analyte)

    # Pair internal standards (prefer same gas_mode first, then nearest mass, then first ISTD)
    for analyte in quant_analytes:
        if is_mapping:
            target = is_mapping.get(analyte.name) or is_mapping.get(analyte.element)
            if target and target in batch.analytes:
                batch.analyte_to_is[analyte.name] = target
                continue
        if istd_analytes:
            same_gas = (
                [i for i in istd_analytes if i.gas_mode and i.gas_mode.lower() == analyte.gas_mode.lower()]
                if analyte.gas_mode
                else []
            )
            candidates = same_gas if same_gas else istd_analytes
            if analyte.mass > 0:
                mass_istds = [i for i in candidates if i.mass > 0]
                if mass_istds:
                    nearest = min(mass_istds, key=lambda a: abs(a.mass - analyte.mass))
                    batch.analyte_to_is[analyte.name] = nearest.name
                    continue
            batch.analyte_to_is[analyte.name] = candidates[0].name

    # Build Sample rows
    seen_ids: set[str] = set()
    for row_idx, (_, row) in enumerate(df.iterrows(), start=1):
        raw_sid = row[s_col]
        if pd.isna(raw_sid) or not str(raw_sid).strip():
            continue
        sample_name = str(raw_sid).strip()
        sample_id = sample_name if sample_name not in seen_ids else f"{sample_name}_{row_idx}"
        seen_ids.add(sample_id)

        stype = _classify_sample_type(str(row[t_col]) if t_col and pd.notna(row[t_col]) else None)

        dil_factor = 1.0
        if d_col and pd.notna(row[d_col]):
            try:
                val = float(str(row[d_col]).replace(",", ".") if decimal == "," else row[d_col])
                if val > 0:
                    dil_factor = val
            except (ValueError, TypeError):
                pass

        level_val: Optional[float] = None
        if l_col and pd.notna(row[l_col]):
            try:
                level_val = float(str(row[l_col]).replace(",", ".") if decimal == "," else row[l_col])
            except (ValueError, TypeError):
                pass

        comment = str(row[c_col]).strip() if c_col and pd.notna(row[c_col]) else None
        acq_dt = _format_acq_dt(row[acq_col]) if acq_col else None

        sample = Sample(
            sample_id=sample_id,
            sample_type=stype,
            sample_name=sample_name,
            comment=comment,
            level=level_val,
            acq_datetime=acq_dt,
            dilution_factor=dil_factor,
        )

        for col_name, name, _, _, _, _ in col_specs:
            raw_val = row[col_name]
            try:
                if pd.isna(raw_val):
                    cps = 0.0
                elif isinstance(raw_val, str) and decimal == ",":
                    cps = float(raw_val.replace(",", "."))
                else:
                    cps = float(raw_val)
            except (ValueError, TypeError):
                cps = 0.0
            sample.raw_intensities[name] = max(0.0, cps)

        batch.add_sample(sample)

    return batch
