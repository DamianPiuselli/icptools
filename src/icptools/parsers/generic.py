"""
Generic multi-vendor CSV/TSV/Excel ingestion helpers (ICP-MS & ICP-OES).
Supports in-memory bytes/streams for local and Pyodide/WASM workbench execution.
"""

import csv
import io
import re
import warnings
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple, Union

import pandas as pd

from ..models import Analyte, Batch, Sample, SampleType

FileSource = Union[str, Path, bytes, BinaryIO]

_EXCEL_EXTS = {".xlsx", ".xls", ".xlsm"}
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0"

_SAMPLE_COL_SYNONYMS = (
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


def infer_generic_column_mapping(df: pd.DataFrame, *, decimal: str = ".") -> Dict[str, Any]:
    """
    Infers metadata columns, analyte columns, and internal standard columns from a raw DataFrame.
    Bare element symbols (e.g., ``Cr``, ``Rh``) are matched only when column values are numeric.
    """
    cols = [str(c) for c in df.columns]
    sample_col = _match_column(cols, _SAMPLE_COL_SYNONYMS)
    type_col = _match_column(cols, _TYPE_COL_SYNONYMS)
    level_col = _match_column(cols, _LEVEL_COL_SYNONYMS)
    dilution_col = _match_column(cols, _DILUTION_COL_SYNONYMS)
    comment_col = _match_column(cols, _COMMENT_COL_SYNONYMS)

    meta_used = {c for c in (sample_col, type_col, level_col, dilution_col, comment_col) if c is not None}
    analyte_cols: List[str] = []
    istd_cols: List[str] = []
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
) -> Batch:
    """
    Parses a vendor-neutral ICP-MS or ICP-OES CSV/TSV/Excel table (or DataFrame)
    into a Batch with automatic metadata detection and optional explicit column overrides.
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

    s_col = sample_col or _match_column(cols, _SAMPLE_COL_SYNONYMS)
    if not s_col or s_col not in df.columns:
        raise ValueError(f"Could not identify a sample name column. Available columns: {cols}")

    t_col = type_col or _match_column(cols, _TYPE_COL_SYNONYMS)
    d_col = dilution_col or _match_column(cols, _DILUTION_COL_SYNONYMS)
    l_col = level_col or _match_column(cols, _LEVEL_COL_SYNONYMS)
    c_col = comment_col or _match_column(cols, _COMMENT_COL_SYNONYMS)

    meta_used = {c for c in (s_col, t_col, d_col, l_col, c_col) if c is not None}

    default_batch_name = batch_name or (Path(resolved_name).stem if resolved_name else "Generic_Batch")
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

        sample = Sample(
            sample_id=sample_id,
            sample_type=stype,
            sample_name=sample_name,
            comment=comment,
            level=level_val,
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
