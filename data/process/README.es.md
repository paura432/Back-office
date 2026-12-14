# Carpeta `data/process`

Esta carpeta contiene **datos procesados/intermedios** y/o artefactos derivados de los pipelines (por ejemplo: datasets limpios, features, agregados, tablas intermedias o resultados de transformaciones).

- **Propósito principal**: separar claramente los datos “raw” de los datos listos para análisis/modelado/consumo por apps.
- **Recomendación**: documenta qué pipeline genera cada artefacto, su esquema, periodicidad, y cómo se valida su calidad (checks, constraints, tests de datos).

## `weekly_performance.py`

Transformaciones pandas puras del pipeline de desempeño de negocio (`data/pipelines/pipeline.py`), una función por cada task de transformación: validación de almacén, cliente y cantidad, normalización del código de almacén, deduplicación por clave natural, una función por KPI del BRIEFING (`inbound_units_count`, `outbound_orders_count`, `stockout_events_count`, `discrepancy_events_count` y la tasa `discrepancy_rate`), filas por almacén, cliente y semana ISO, cobertura (`ok`, `no_activity`, `capture_gap`, `not_instrumented`), ventana de recálculo y señales de calidad. No leen ni escriben en ninguna base de datos. Se ha puesto aquí, y no un dataset, porque el enunciado del pipeline pide guardar en `data/process/` los scripts de transformación reutilizables. Tests en `tests/pipelines/test_weekly_performance.py` y, a través de las tasks del pipeline, en `tests/pipelines/test_pipeline.py`.

## `sales_forecast_features.py`

Funciones pandas puras del pronóstico de ventas: `load_sales` (comprueba `data/raw/trackflow_sales.csv` contra el BRIEFING de sales forecasting y trata los nulos), `add_time_features` (lags, estadísticas rodantes y mes cíclico calculados de forma causal, más esos mismos valores escalados por la media de los 12 meses anteriores) `split_train_test` (primeros 8 años para entrenar y últimos 2 para probar, con corte por fecha) y `time_series_folds` (folds de validación cruzada con ventana creciente, equivalentes a `TimeSeriesSplit` sin depender de scikit-learn). Las usa `scripts/train_sales_forecast.py`; tests en `tests/pipelines/test_sales_forecast.py` y `tests/pipelines/test_sales_forecast_cv.py`. Resultados y diseño en `data/eval/sales_forecast/README.md`.

## `rag.py`

Parte de indexación del asistente comercial (Hito 7, RAG): `embed(text)` (modelo de embeddings de 4Geeks, el mismo para chunks y preguntas) y `setup()`, que lee `docs/company-knowledge-base/`, divide cada documento del BRIEFING en chunks semánticos (bloques de párrafo o lista, sin cortar nunca una regla) y los guarda en la colección `trackflow_knowledge` de Qdrant con IDs deterministas. Se ejecuta con `uv run --project data/pipelines python -m data.process.rag`. Tests en `tests/pipelines/test_rag.py`; diseño en `docs/rag/rag-design.md`.
