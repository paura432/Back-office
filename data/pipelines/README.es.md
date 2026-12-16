# Carpeta `data/pipelines`

Esta carpeta agrupa **todos los pipelines de datos del monorepo** relacionados con la compañía: procesos de ingesta, ETL/ELT, limpieza, transformación y carga hacia sistemas analíticos o de producción.

Cada subcarpeta o archivo dentro de `data/pipelines/` debe representar **un pipeline o conjunto de jobs** (por ejemplo `sales-etl`, `telemetry-stream`, `customer-segmentation`) e incluir la configuración necesaria (scripts, orquestación, conectores, esquemas, etc.).

- **Propósito principal**: unificar en un único lugar la lógica de movimiento y transformación de datos que soporta las aplicaciones y analíticas de la compañía.
- **Recomendación**: documenta aquí los pipelines que vayas añadiendo, describiendo su objetivo, orígenes/destinos de datos, dependencias y cómo ejecutarlos en desarrollo, pruebas y producción.

## `rag.py` — asistente comercial (RAG)

Recuperación y generación del asistente del Hito 7: `retrieve()` (top-k de Qdrant filtrado por `min_score`), `generate_answer()` (prompt con la voz de un account manager de TrackFlow + modelo de generación de 4Geeks) y `query()` = `retrieve()` + `generate_answer()`, la única entrada que usa `POST /knowledge/query`. El agente LangGraph (`services/agent`) llama en cambio a `retrieve()` y `generate_answer()` como nodos separados. La indexación está en `data/process/rag.py`. Diseño y evaluación: [`docs/rag/rag-design.md`](../../docs/rag/rag-design.md).

## `business_performance` — pipeline de desempeño de negocio

Calcula, a partir de `public.telemetry_events`, el «Reporte Semanal de Desempeño por Almacén y Cliente» del BRIEFING de data pipelines y lo guarda en `reporting.weekly_warehouse_client_performance`: una fila por almacén, cliente y semana ISO con el volumen de entrada, el throughput de salida, la frecuencia de quiebre de stock y la tasa de discrepancia. El diseño está en [`PIPELINE_DESIGN.md`](PIPELINE_DESIGN.md); su §9 resume la implementación, los subflows, los tests y el dashboard `/reporting` del backoffice.

```text
data/pipelines/
  pipeline.py                     business_performance_flow, sus cinco subflows (extracción, transformación,
                                  calidad, carga y snapshot) con sus tasks, y la línea de comandos
  business_performance/
    config.py                     parámetros no secretos: semanas, cron, candado
    storage.py                    SQL de la fuente (telemetry_events) y del destino (reporting.*)
    entrypoints.py                lo único que importa services/reporting
    synthetic.py                  eventos de inventario sintéticos para telemetry_test
  pyproject.toml, uv.lock         Prefect 3.4.5, pandas 3.1.1, psycopg 3.2.6
data/process/weekly_performance.py  transformaciones pandas puras (una función por KPI)
tests/pipelines/                  tests unitarios de las tasks, de los subflows y del flow completo
data/raw/business_performance/    eventos sintéticos generados (no se versionan)
data/eval/business_performance/   resumen JSON de cada corrida (runs/, no se versiona) y evidencias
```

### Base de datos y variables

Las migraciones `services/api/supabase/migrations/20261106193654_create_reporting_schema.sql` (esquema `reporting`, `pipeline_runs` y roles de grupo `reporting_writer` y `reporting_reader`) y `20261130140000_create_weekly_warehouse_client_performance.sql` (tabla del BRIEFING, su histórico y `pipeline_run_weeks`) crean el destino. Con el Supabase local en marcha (`services/api/README.md`):

```sh
npx supabase migration up --local --workdir services/api
docker exec -i supabase_db_trackflow-back-office psql -U postgres -d postgres \
  -c "create role trackflow_pipeline_local login password '<local password>' in role telemetry_reader, reporting_writer" \
  -c "create role trackflow_reporting_local login password '<local password>' in role reporting_reader"
```

| Variable | Rol de login | Para qué |
|---|---|---|
| `BUSINESS_PERFORMANCE_SOURCE_DSN` | miembro de `telemetry_reader` | Leer `telemetry_events`. Si no está, se usa el bloque `Secret` `business-performance-source-dsn` |
| `BUSINESS_PERFORMANCE_REPORTING_DSN` | miembro de `reporting_writer` | Escribir en `reporting`. Si no está, bloque `Secret` `business-performance-reporting-dsn` |
| `PREFECT_API_URL` | — | Servidor de Prefect. Sin ella, `pipeline.py` arranca uno temporal para esa corrida |
| `BUSINESS_PERFORMANCE_EVAL_DIR` | — | Carpeta del resumen de cada corrida (por defecto `data/eval/business_performance/runs`) |

### Ejecución

Desde la raíz del repositorio:

```sh
uv sync --project data/pipelines --frozen
uv run --project data/pipelines python data/pipelines/pipeline.py                         # última semana cerrada + semanas tardías
uv run --project data/pipelines python data/pipelines/pipeline.py --start 2026-11-02 --end 2026-11-30   # semanas que contienen el periodo
```

Con el entorno activado (`source data/pipelines/.venv/bin/activate`) vale `python data/pipelines/pipeline.py`. Termina con código 0 y el resumen de la corrida en JSON, o con código 1 si la corrida falla o se salta.

**Frecuencia:** semanal, los lunes a las 04:00 UTC (deployment `business-performance-weekly`, una corrida a la vez y las demás en cola), para que el reporte esté fresco el lunes por la mañana en los dos almacenes. Para servir el deployment, que también ejecuta los disparos de `POST /reporting/pipeline-runs`:

```sh
uv run --project data/pipelines prefect server start --host 127.0.0.1 --port 4200
PREFECT_API_URL=http://127.0.0.1:4200/api uv run --project data/pipelines python data/pipelines/pipeline.py --serve
```

### Datos de prueba

Ninguno de los cuatro eventos del BRIEFING se emite todavía: con los datos reales las semanas no tienen filas y su cobertura sale `not_instrumented`. Para probar con datos se generan eventos sintéticos (deterministas e idempotentes) que solo se insertan en una base llamada `telemetry_test`:

```sh
uv run --project data/pipelines python -m data.pipelines.business_performance.synthetic \
  --start 2026-10-26 --end 2026-11-30 --dsn-env REPORTING_TEST_ADMIN_DSN \
  --jsonl data/raw/business_performance/synthetic_events.jsonl
```

### Tests

Están en `tests/pipelines/`, en la raíz del monorepo (PIPELINE_DESIGN.md §9). Desde la raíz:

```sh
uv sync --project data/pipelines --frozen --extra dev
uv run --project data/pipelines python -m pytest tests/pipelines/test_pipeline.py   # unitarios de las tasks
uv run --project data/pipelines python -m pytest tests/pipelines                    # todos
```

`test_pipeline.py`, `test_weekly_performance.py` y `test_subflows.py` no usan base de datos: los eventos están en memoria (`tests/pipelines/inventory_events.py`). Los del flow completo (`tests/pipelines/test_pipeline_flow.py`) necesitan `REPORTING_TEST_PIPELINE_DSN` (login con `telemetry_reader` y `reporting_writer`) y `REPORTING_TEST_ADMIN_DSN` (rol con BYPASSRLS) sobre `telemetry_test` con las migraciones aplicadas; si no están, se saltan.

### Versiones

Prefect 3.4.5 es la versión más reciente compatible con `fastapi==0.115.12`, que fija `services/api` (la API usa `prefect-client` de la misma versión para disparar el deployment). `pyproject.toml` limita además `pydantic-settings`, FastAPI y SQLAlchemy, con los que Prefect 3.4.5 avisa o deja de funcionar (el scheduler no crea las corridas del cron con SQLAlchemy 2.1).
