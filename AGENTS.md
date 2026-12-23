# AGENTS.md — Guía de Uso de `icptools` para Agentes de IA y Desarrolladores

Esta guía define las mejores prácticas, la arquitectura del dominio y los flujos analíticos estándar de ICP-MS e ICP-OES implementados en `icptools`. Está optimizada para que agentes autónomos de IA y desarrolladores humanos puedan interactuar con la biblioteca de forma idiomática, robusta y reproducible.

---

## 1. Filosofía y Principios Clave

1. **Modelos de Dominio Orientados a Objetos (`models.py`)**:
   * Todos los datos analíticos se encapsulan en `Batch`, `Sample` y `Analyte`.
   * Los cálculos nunca modifican estructuras crudas `dict` o `DataFrame` a mano; se utiliza `Processor(batch)`.
2. **El Excel con Fórmulas es el Entregable Analítico Primario**:
   * Los clientes y laboratorios bajo norma ISO 17025 auditan las celdas de Excel buscando fórmulas nativas (`SLOPE`, `INTERCEPT`, `RSQ`, cocientes de estándar interno, dilución y evaluación condicional contra el LoQ).
   * La biblioteca implementa el motor [`export_excel_formula_report`](src/icptools/reporting.py) para este fin.
3. **Manejo Estricto de Unidades**:
   * Concentración Instrumental en vial: **$\mu\text{g/L}$**.
   * Muestra Líquida: **$\mu\text{g/L}$** o **$\text{mg/L}$** ($\text{Conc. Final} = \text{Conc. Inst.} \times \text{Factor Dilución}$).
   * Muestra Sólida (Base Seca): **$\text{mg/kg}$** ($\text{Conc. Final} = \frac{\text{Conc. Inst.} \times (\text{Volumen [mL]} / 1000) \times \text{Factor Dilución}}{\text{Masa Húmeda [g]} \times (1 - \%\text{Humedad} / 100)}$).
4. **Prevención de Errores `#VALUE!` en Excel**:
   * Cuando una concentración es inferior al límite de cuantificación ($\text{Conc} < \text{LoQ}$), el reporte de cliente evalúa una cadena de texto (ej. `"< 0.10"`).
   * **Regla para agentes**: Para cambiar unidades de $\mu\text{g/L}$ a $\text{mg/L}$, **nunca** dividas una celda de texto en Excel (`="< 0.10" / 1000`). En su lugar, usa el parámetro nativo `unit="mg/L"` en el exportador para que la conversión se aplique sobre las celdas numéricas de la Sección 2.
5. **Co-localización de Scripts e Informes con los Datos (Trazabilidad y Procedencia)**:
   * **Regla estricta para agentes**: Todo script de procesamiento en Python (`process_run.py` u homólogo) y el reporte generado (`.xlsx`) deben residir y guardarse directamente en la misma carpeta que contiene los archivos crudos de la corrida (`FQ_COUNTS.xlsx`, `CAL.xlsx`, planilla de pesadas).
   * **Por qué**: Incluso cuando los informes Excel generados son autocontenidos y auditables mediante fórmulas nativas vivas, el script en Python constituye la documentación inequívoca de procedencia analítica (especifica qué modelo de calibración/ponderación se aplicó, qué LoQs instrumentales se definieron, qué asignación de diluciones se usó y cómo se asociaron los lotes). Guardar el script junto a los datos garantiza la reproducibilidad total a largo plazo.

---

## 2. Mapa Rápido de Componentes

| Módulo / Clase | Propósito | Cuándo usarlo |
| :--- | :--- | :--- |
| `Batch` | Contenedor principal de la corrida analítica | Siempre: agrupa analitos, estándares internos, muestras y exclusiones no destructivas |
| `Sample` | Entidad de muestra individual | Calibradores, blancos, QCs, muestras desconocidas, `excluded`, `client_name` / `display_name` |
| `Analyte` | Definición de elemento/isótopo o línea ICP-OES | Configuración de elementos, modo de gas (`He`, `No Gas`) y designación de ISTD |
| `parse_agilent_counts` | Parser de Excel de Agilent MassHunter (path o `bytes`) | Importar cuentas CPS, `CPS RSD` y metadatos de corridas reales |
| `parse_agilent_calibration` | Parser de tabla `CAL.xlsx` de Agilent (path o `bytes`) | Extraer niveles normalizados a $\mu\text{g/L}$ y mapeo de ISTD |
| `apply_calibration_table` | Asigna concentraciones conocidas a los calibradores | Vincula `CAL.xlsx` con el `Batch` |
| `parse_generic_counts` / `list_excel_sheets` / `detect_delimiter` / `detect_header_row` | Ingesta genérica multi-fabricante CSV/TSV/Excel e ICP-OES | Exportaciones Thermo, PerkinElmer, CSV europeos (`;`/`,`) o longitudes de onda (`Fe 238.204`) |
| `parse_sample_prep` / `apply_sample_prep` | Ingesta de pesadas, humedades y dilución (path o `bytes`) | Cargar planillas de preparación (.xlsx/.csv, encabezados ES/EN) en el `Batch` |
| `BUILTIN_STANDARD_MIXES` / `get_standard_mix` | Catálogo de mezclas certificadas (`StandardMix`) | `Merck_Certipur_VI`, `EPA_200_8_Mix_10ppm`, `Major_Cations_1000ppm` |
| `Processor` | Motor del pipeline de cálculo | IS recovery $\rightarrow$ IS-correction $\rightarrow$ Calibración $\rightarrow$ Blancos $\rightarrow$ Prep Math |
| `estimate_instrumental_lod_loq` | Estimador de LoD/LoQ instrumental desde blancos | Calcula $3\sigma_{\text{blk}}/m$ y $10\sigma_{\text{blk}}/m$ usando $\ge 2$ réplicas `CalBlk` |
| `run_diagnostics` / `diagnostics_to_dataframe` / `DiagnosticAlert` | Diagnósticos estructurados ICP-MS / ICP-OES | Detecta ISTD fuera de rango, CPS RSD alto, $R^2$/`%RE`, over-range, MBLK alto y duplicados sin pareja |
| `QCEvaluator` / `get_qc_summary` | Auditoría QA/QC ISO 17025 / EPA | Evalúa `% ISTD`, `CCV`/`CRM`, `DUP` (`% RPD`) y `SPIKE` (`% Rec`) |
| `export_excel_formula_report` / `export_excel_formula_bytes` | Exportador nativo de Excel con fórmulas vivas | Hoja analítica completa + hoja QA/QC opcional (path, `BytesIO` o `bytes`) |
| `export_split_dilution_report` / `export_split_dilution_bytes` | Generador del reporte de 3 pestañas | Mayoritarios diluidos (`mg/L`) + trazas sin diluir (`ug/L`) + Unificado vivo |
| `select_optimal_dilution` / `export_multidilution_report` / `export_multidilution_bytes` | Motor *auto-ranging* multi-dilución (N niveles) | Selecciona automáticamente la mejor dilución en rango por analito/muestra + hoja QA/QC completa |
| `export_html_report` / `export_html_report_bytes` | Reporte HTML interactivo standalone (Plotly + Jinja2) | Dashboard Light/Dark (online CDN u offline embebido) complementario al Excel |
| `LabProfile` / `QCLimits` | Perfil reutilizable de laboratorio en TOML | ISTDs preferidos, LoQs por defecto, límites QA/QC y mezclas `StandardMix` propias |
| `RunRecipe` / `SampleOverride` | Registro determinístico en TOML + generador `process_run.py` | Reproducibilidad exacta entre scripts Python, CLI y webapp |
| `icptools-app` | Workbench interactivo en navegador (Streamlit / `stlite` WASM) | Flujo sin código en 6 pestañas (local o 100% client-side en GitHub Pages) |

---

## 3. Recetas Típicas de Laboratorio (ICP-MS)

### Receta 1: Muestras de Agua / Líquidas Directas con Calibración Agilent

Este es el caso más común: aguas superficiales, subterráneas o de consumo procesadas a partir de archivos de MassHunter.

```python
from pathlib import Path
from icptools import (
    parse_agilent_counts,
    parse_agilent_calibration,
    apply_calibration_table,
    Processor,
    export_excel_formula_report,
)

# Siempre co-localizar el script con los datos crudos
data_dir = Path(__file__).resolve().parent

# 1. Cargar datos del instrumento y tabla de calibración
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
cal_data = parse_agilent_calibration(data_dir / "CAL.xlsx")
apply_calibration_table(batch, cal_data)

# 2. Ejecutar procesamiento con blank_offset (ideal para trazas cerca de cero)
proc = Processor(batch, weighting="blank_offset")
proc.process()

# 3. Exportar Excel nativo con fórmulas en la misma carpeta
export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Reporte_Aguas.xlsx",
    instrument_loqs={"Cr52": 0.2, "As75": 0.5, "Pb208": 0.1},
    report_title="Monitoreo de Aguas Superficiales",
)
```

---

### Receta 2: Doble Dilución (3 Pestañas: Altos Diluidos + Bajos Sin Diluir + Unificado)

En matrices ambientales (ej. cuencas fluviales), los cationes mayoritarios ($\text{Na}$, $\text{Mg}$, $\text{K}$, $\text{Ca}$) saturan el detector sin diluir, mientras que las trazas ($\text{Cr}$, $\text{Ni}$, $\text{Cu}$, $\text{As}$, $\text{Pb}$) caen bajo el LoQ si se diluyen. Se miden ambas y se consolida un reporte en 3 pestañas.

```python
from pathlib import Path
from icptools import (
    parse_agilent_counts,
    apply_calibration_table,
    Processor,
    export_split_dilution_report,
)

data_dir = Path(__file__).resolve().parent

# 1. Cargar y calibrar
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, data_dir / "CAL.xlsx")

# 2. Procesar
proc = Processor(batch, weighting="blank_offset")
proc.process()

# 3. Definir grupos de analitos
altos = ["Na23", "Mg24", "K39", "Ca44"]
bajos = ["Cr52", "Mn55", "Fe56", "Ni60", "Cu63", "Zn66", "As75", "Cd111", "Pb208"]

# 4. Exportar reporte de 3 pestañas en la misma carpeta
# Pestaña 1: Altos (mg/L, DF=100)
# Pestaña 2: Bajos (ug/L, DF=1)
# Pestaña 3: Unificado (enlace vivo a las pestañas 1 y 2 sin errores #VALUE!)
export_split_dilution_report(
    batch=batch,
    output_path=data_dir / "REPORTE_CONSOLIDADO_3_PESTANIAS.xlsx",
    high_analytes=altos,
    low_analytes=bajos,
    high_units="mg/L",
    low_units="ug/L",
    instrument_loqs={"Cr52": 0.2, "As75": 0.5, "Pb208": 0.1, "Na23": 0.05},
    report_title="Monitoreo Ambiental - Cuenca Fluvial",
)
```

---

### Receta 3: Digestión de Muestras Sólidas (Suelo/Sedimento/Lodo) con Humedad y Blanco de Método

Muestras sólidas digeridas por microondas (ej. $0.5\text{ g}$ llevados a $50\text{ mL}$).
Se resta el blanco de método (`MBLK`) correspondiente al lote de digestión (`prep_group`) y se corrige por porcentaje de humedad para reportar en base seca.

```python
from pathlib import Path
from icptools.models import Batch, Sample, Analyte, SampleType, SampleMatrix
from icptools.pipeline import Processor
from icptools.reporting import export_excel_formula_report

data_dir = Path(__file__).resolve().parent

batch = Batch(name="Soil_Digestion_Run")
batch.add_analyte(Analyte("Pb208", "Pb", 208))
batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
batch.analyte_to_is["Pb208"] = "Rh103"

# 1. Estándares de calibración (Líquidos, ug/L)
for level, cps in [(0.0, 50.0), (10.0, 5000.0), (100.0, 50000.0)]:
    s = Sample(f"STD_{level}", SampleType.BLANK if level == 0 else SampleType.STANDARD)
    s.known_concentrations["Pb208"] = level
    s.raw_intensities = {"Pb208": cps, "Rh103": 50000.0}
    batch.add_sample(s)

# 2. Blanco de Método (digestado junto con el lote "LOTE_SUELOS_01")
mblk = Sample("MBLK_01", SampleType.METHOD_BLANK, prep_group="LOTE_SUELOS_01", matrix=SampleMatrix.SOLID)
mblk.mass = 0.5000  # 0.5 g
mblk.final_volume = 50.0  # 50 mL
mblk.raw_intensities = {"Pb208": 500.0, "Rh103": 50000.0}  # Contaminación ~ 1 ug/L
batch.add_sample(mblk)

# 3. Muestra de Suelo con 20% de humedad (Masa húmeda 0.50 g -> Masa seca 0.40 g)
soil = Sample("SUELO_01", SampleType.UNKNOWN, prep_group="LOTE_SUELOS_01", matrix=SampleMatrix.SOLID)
soil.mass = 0.5000
soil.percent_humidity = 20.0
soil.final_volume = 50.0
soil.dilution_factor = 1.0
soil.raw_intensities = {"Pb208": 15000.0, "Rh103": 50000.0}
batch.add_sample(soil)

# 4. Procesar y Exportar
proc = Processor(batch)
proc.process()

export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Reporte_Suelos_Auditables.xlsx",
    analytes=["Pb208"],
    instrument_loqs={"Pb208": 0.1},
    report_title="Control de Metales en Suelos",
)
```

En la hoja generada:
* La Sección 2 contendrá la fórmula nativa:
  `=(((InstrConc - MBLK) * (Vol/1000) * Dilution) / (Mass * (1 - Hum/100)))`
* El resultado final en la Sección 3 estará auditado en $\text{mg/kg}$ sobre base seca.

---

### Receta 4: Batch Mixto (Efluentes Líquidos + Sólidos en una misma corrida)

En una misma secuencia de ICP-MS se miden efluentes (líquidos directos o diluidos) junto con muestras sólidas de lodo digerido:

```python
from pathlib import Path
from icptools.models import Sample, SampleType, SampleMatrix
from icptools.pipeline import Processor
from icptools.reporting import export_excel_formula_report

data_dir = Path(__file__).resolve().parent
# Muestra líquida (no tiene masa ni volumen de digestión; usa Conc * Dilution)
effluent = Sample("EFLUENTE_01", SampleType.UNKNOWN, matrix=SampleMatrix.LIQUID)
effluent.dilution_factor = 5.0  # Diluido 1:5
effluent.raw_intensities = {"Cu63": 12000.0, "Sc45": 50000.0}
batch.add_sample(effluent)

# Muestra sólida (utiliza masa, volumen y % humedad)
sludge = Sample("LODO_01", SampleType.UNKNOWN, matrix=SampleMatrix.SOLID, prep_group="BATCH_LODOS")
sludge.mass = 0.5200
sludge.final_volume = 50.0
sludge.percent_humidity = 15.0
sludge.raw_intensities = {"Cu63": 25000.0, "Sc45": 50000.0}
batch.add_sample(sludge)

proc = Processor(batch)
proc.process()
export_excel_formula_report(batch, data_dir / "Batch_Mixto.xlsx")
```

El motor exportador activa automáticamente las columnas de preparación (`Mass`, `% Humidity`, `Vol`) y aplica la fórmula de líquido a las filas líquidas y la de sólido a las filas sólidas.

---

### Receta 5: Carga Automatizada de Planilla de Preparación (Pesadas y Humedades)

En lugar de cargar masas y volúmenes muestra por muestra en código, se utiliza una planilla Excel o CSV de preparación de laboratorio (con columnas en español o inglés como `Muestra`, `Masa (g)`, `Volumen (mL)`, `% Humedad`, `Factor Dilución`, `Lote`, `Tipo Muestra`):

```python
from pathlib import Path
from icptools import (
    parse_agilent_counts,
    parse_agilent_calibration,
    apply_calibration_table,
    apply_sample_prep,
    Processor,
    export_excel_formula_report,
)

data_dir = Path(__file__).resolve().parent

# 1. Cargar datos del equipo y calibración
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, data_dir / "CAL.xlsx")

# 2. Inyectar pesadas y preparación desde la planilla del laboratorio
apply_sample_prep(batch, data_dir / "PLANILLA_PREPARACION.xlsx")

# 3. Procesar y generar reporte en la misma carpeta
proc = Processor(batch)
proc.process()

export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Reporte_Suelos_Automatizado.xlsx",
    report_title="Control de Metales en Suelos y Sedimentos",
)
```

---

### Receta 6: Exclusiones No Destructivas, `LabProfile`, `RunRecipe.toml` y Reporte HTML

Para flujos auditables reutilizables entre Python, CLI y la webapp:

```python
from pathlib import Path
from icptools import (
    LabProfile,
    Processor,
    RunRecipe,
    apply_calibration_table,
    diagnostics_to_dataframe,
    export_excel_formula_report,
    export_html_report,
    get_standard_mix,
    parse_agilent_calibration,
    parse_agilent_counts,
    run_diagnostics,
)

data_dir = Path(__file__).resolve().parent
profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")

batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, parse_agilent_calibration(data_dir / "CAL.xlsx"))
profile.apply_istd_preferences(batch)

# Exclusiones no destructivas y mapeo de nombre de cliente (se preservan IDs crudos)
batch.exclude_sample("WASH_01", reason="Acid rinse blank")
batch.exclude_calibration_point("Fe56", "S9")  # solo para Fe56
batch.set_client_name("26-001", "MUESTRA_CLIENTE_A")

# Ponderación por analito (opcional)
batch.analyte_weightings["Pb208"] = "1/x^2"

# Alternativa si no hay CAL.xlsx: aplicar mezcla certificada
# mix = get_standard_mix("Merck_Certipur_VI", custom_mixes=profile.standard_mixes)
# batch.apply_standard_mix(mix, levels={"S0": 0.0, "S1": 1.0, "S2": 10.0, "S3": 100.0})

proc = Processor(batch, weighting=profile.default_weighting)
proc.process()

# Diagnósticos estructurados
alerts = run_diagnostics(batch, proc, is_limits=profile.qc_limits.is_recovery, instrument_loqs=profile.default_loqs)
print(diagnostics_to_dataframe(alerts).to_string(index=False))

# Exportar Excel vivo + HTML interactivo offline + receta TOML + script co-localizado
export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Reporte_Auditable.xlsx",
    instrument_loqs=profile.default_loqs,
    weighting=profile.default_weighting,
    include_qc_sheet=True,
)
export_html_report(
    batch=batch,
    processor=proc,
    output_path=data_dir / "Reporte_Interactivo.html",
    lab_name=profile.name,
    instrument_loqs=profile.default_loqs,
    offline=True,
)
recipe = RunRecipe.from_batch(
    batch,
    proc,
    instrument_loqs=profile.default_loqs,
    qc_limits=profile.qc_limits,
    notes="Excluido lavado WASH_01 y punto saturado S9 en Fe56.",
)
recipe.save_toml(data_dir / "run_recipe.toml")
(data_dir / "process_run.py").write_text(
    recipe.generate_python_script(output_filename="Reporte_Auditable.xlsx"),
    encoding="utf-8",
)
```

---

### Receta 7: Ingesta Genérica CSV / ICP-OES y Reporte Auto-Ranging Multi-Dilución

Para exportaciones CSV/TSV/Excel de otros fabricantes (Thermo, PerkinElmer, ICP-OES con longitudes de onda como `Fe 238.204`) o lotes con múltiples diluciones (`1x`, `10x`, `100x`):

```python
from pathlib import Path
from icptools import (
    Processor,
    detect_delimiter,
    detect_header_row,
    export_multidilution_report,
    get_standard_mix,
    parse_generic_counts,
)

data_dir = Path(__file__).resolve().parent
raw_bytes = (data_dir / "oes_run.csv").read_bytes()
delim = detect_delimiter(raw_bytes)
hdr = detect_header_row(raw_bytes, filename="oes_run.csv", delimiter=delim)

batch = parse_generic_counts(raw_bytes, filename="oes_run.csv", header_row=hdr, delimiter=delim, decimal=",")
mix = get_standard_mix("Major_Cations_1000ppm")
if mix is not None:
    batch.apply_standard_mix(mix, levels={"S0": 0.0, "S1": 1.0, "S2": 10.0, "S3": 100.0})

proc = Processor(batch, weighting="1/x")
proc.process()

export_multidilution_report(
    batch=batch,
    output_path=data_dir / "Reporte_MultiDilucion.xlsx",
    weighting="1/x",
    include_qc_sheet=True,
)
```

---

## 4. Opciones de Ponderación de Calibración (`weighting`)

Al instanciar `Processor(batch, weighting=...)` (o por analito vía `batch.analyte_weightings[analito] = ...`):

* `"none"`: Regresión lineal por mínimos cuadrados ordinarios ($W_i = 1$, $y = mx + b$). Útil cuando el rango es estrecho (menos de 2 órdenes de magnitud).
* `"blank_offset"`: **Recomendado para ICP-MS en trazas**. Fija el intercepto exactamente en la respuesta del blanco de calibración ($x=0$) y calcula la pendiente óptima $m = \frac{\sum x(y - b)}{\sum x^2}$. Garantiza que el blanco dé exactamente $0.0\ \mu\text{g/L}$ y previene concentraciones negativas artificiales en trazas.
* `"1/x"`: Ponderación real de varianza $W_i = 1 / \max(x_i, x_{\text{floor}})$ (minimiza $\sum W_i (y_i - \hat{y}_i)^2$, donde $x_{\text{floor}}$ es el menor estándar positivo). Ideal para rangos de 2 a 4 órdenes de magnitud; el exportador Excel agrega automáticamente una columna `Weight (1/x)` y fórmulas WLS `SUMPRODUCT` vivas.
* `"1/x^2"`: Ponderación real de varianza $W_i = 1 / \max(x_i, x_{\text{floor}})^2$. Óptima para rangos amplios (3–5 órdenes de magnitud) con `%RSD` constante; también emite fórmulas WLS `SUMPRODUCT` vivas en Excel.

Para estimar LoD/LoQ instrumentales desde réplicas `CalBlk` ($\ge 2$): `estimate_instrumental_lod_loq(batch, proc, analyte_name)`.

---

## 5. Reglas de Validación para Agentes Autónomos

Antes de considerar una tarea analítica como completada:

1. **Verificar $R^2$, `%RE` y ajuste de Calibración**:
   ```python
   from icptools import get_calibration_summary

   cal_sum = get_calibration_summary(proc)
   for _, row in cal_sum.iterrows():
       assert row["Fit Successful"] is True
       assert row["R-squared"] >= 0.995, f"R2 bajo para {row['Analyte']}: {row['R-squared']}"
       if row["Max |%RE|"] is not None:
           assert row["Max |%RE|"] <= 20.0, f"%RE alto para {row['Analyte']}: {row['Max |%RE|']:.1f}%"
   ```
2. **Ejecutar Diagnósticos y QA/QC**:
   ```python
   from icptools import diagnostics_to_dataframe, get_qc_summary, run_diagnostics

   alerts = run_diagnostics(batch, proc, instrument_loqs=loqs)
   print(diagnostics_to_dataframe(alerts).to_string(index=False))
   print(get_qc_summary(batch).to_string(index=False))
   ```
3. **Verificar Ausencia de Errores en Fórmulas de Excel (y paridad vía LibreOffice si está instalado)**:
   ```python
   import openpyxl

   wb = openpyxl.load_workbook(archivo_salida, data_only=False)
   for ws in wb.worksheets:
       for row in ws.iter_rows(values_only=True):
           for cell in row:
               val = str(cell or "")
               assert not any(err in val for err in ["#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:"])
   ```
4. **Comprobar Réplicas de Campo y Duplicados**:
   Calcular el RPD (Relative Percent Difference) entre réplicas (como `ALPHA` y `BETA`). Para elementos mayoritarios, el RPD esperado es $< 10\%$.

---

## 6. Caso de Referencia Canónico (`examples/environmental_water_study/`)

Para un ejemplo completo, funcional y auditable con archivos de Agilent MassHunter reales (anonimizados), consulta el directorio [`examples/environmental_water_study/`](examples/environmental_water_study/):
* `CAL.xlsx`: Tabla de calibración con 6 niveles y 4 estándares internos ($\text{Sc}^{45}, \text{Ge}^{72}, \text{In}^{115}, \text{Bi}^{209}$).
* `FQ_COUNTS.xlsx`: Cuentas instrumentales crudas con réplicas y dilución 1:100.
* `process_run.py`: Script de procesamiento ejecutable co-localizado con los datos.
* `Reporte_Consolidado_3_Pestanias.xlsx`: Entregable final generado con fórmulas nativas vivas.
* `README.md`: Documentación del caso de estudio ambiental.

---

## 7. Desarrollo y Extensión de la Biblioteca — Pipeline Agéntico

Para evolucionar `icptools` por fases incrementales (ver [`BACKLOG.md`](BACKLOG.md)):

1. **Especificación previa (`docs/specs/`)**: Antes de implementar un nuevo modelo matemático, ponderación, parser, esquema TOML o fórmula Excel, redactar la spec usando [`docs/specs/TEMPLATE.md`](docs/specs/TEMPLATE.md).
2. **Skills para agentes**:
   - Procesamiento de corridas analíticas: [`.agents/skills/icptools-data-processing/SKILL.md`](.agents/skills/icptools-data-processing/SKILL.md).
   - Desarrollo y extensión por *vertical slices*: [`.agents/skills/icptools-dev-workflow/SKILL.md`](.agents/skills/icptools-dev-workflow/SKILL.md).
3. **Regresión numérica y paridad con Excel (`tests/golden/`)**: Mantener `tests/golden/test_golden_pipelines.py` pasando con tolerancia `1e-12` y paridad numérica verificada vía LibreOffice headless (`0` errores en fórmulas). No sobrescribir archivos crudos ni reportes versionados en `examples/environmental_water_study/` ni en `local_data/`.
4. **Verificación obligatoria antes de cerrar un cambio**:
   ```bash
   make check
   ```
   Ejecuta `ruff check .`, `ruff format --check .`, `mypy src/icptools` y `pytest`.
