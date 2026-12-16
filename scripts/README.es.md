# Carpeta `scripts`

Esta carpeta contiene **scripts auxiliares** del monorepo: automatizaciones de desarrollo, utilidades de mantenimiento, tareas repetitivas (setup, lint, migraciones, generación de datos, etc.) y tooling interno.

- **Propósito principal**: agrupar herramientas de soporte que no pertenecen a una app/agente/pipeline específico, pero facilitan el trabajo del equipo.
- **Recomendación**: documenta cada script (qué hace, parámetros, requisitos, ejemplos de uso) y procura que sean reproducibles (y seguros) en distintos entornos.

## `train_sales_forecast.py`

Entrena y evalúa el pronóstico de ingresos mensuales (Random Forest con 2016-2023, probado sobre 2024-2025) y escribe métricas, predicciones y gráficos en `data/eval/sales_forecast/`. Las dependencias están declaradas dentro del script (metadatos inline, gestionados con `uv add --script`) y fijadas en `train_sales_forecast.py.lock`, así que no necesita un `pyproject.toml` en la raíz ni `pip`. Se ejecuta desde la raíz del repositorio, sin parámetros:

```sh
uv run scripts/train_sales_forecast.py
```

La elección del algoritmo está justificada en la cabecera del script; los resultados y la explicación de las métricas, en `data/eval/sales_forecast/README.md`.

## `evaluate_sales_forecast.py`

Evalúa el mismo Random Forest (importa `make_model` de `train_sales_forecast.py`) con validación cruzada temporal (`TimeSeriesSplit`, 5 folds de un año natural sobre 2017-2023), una curva de aprendizaje y posibles acciones correctivas; los años de prueba 2024-2025 no se usan nunca. Comprueba que los folds conservan el orden cronológico y que los features de lag/rolling no filtran información entre folds. Escribe `data/eval/learning_curve.png` y `data/eval/sales_forecast/evaluation_cv.json`; el diagnóstico está en `data/eval/evaluation_report.md`. Dependencias inline, fijadas en `evaluate_sales_forecast.py.lock`:

```sh
uv run scripts/evaluate_sales_forecast.py
```

## `nightly_export.py`

Trabajo nocturno de telemetría (ticket DEV-53). Para el día objetivo (`TARGET_DATE=YYYY-MM-DD` o, por defecto, ayer en UTC) exporta las filas de `public.telemetry_events` de ese día UTC a `data/raw/telemetry_YYYY-MM-DD.csv` si el archivo aún no existe, lanza como subproceso el pipeline de desempeño de negocio (`data/pipelines/pipeline.py --start D --end D+1`) y registra la ejecución en `public.job_runs` mediante `services/job_runner`. El CSV es una copia de auditoría: el pipeline lee de la base de datos, no del archivo. Es un proceso aparte de la API y no importa nada de FastAPI.

```sh
uv run --project data/pipelines --frozen python scripts/nightly_export.py
TARGET_DATE=2026-11-06 uv run --project data/pipelines --frozen python scripts/nightly_export.py
```

- **Máquina de estados:** `pending → processing → completed | failed`. Cualquier excepción, también un `SIGTERM`, deja la fila en `failed` con el mensaje; nunca se queda en `processing`.
- **Candado:** si hay una fila `nightly_export` en `processing`, la nueva instancia registra `status=cancelled reason=processing_lock` y sale con 0. Un índice único parcial hace atómico el paso a `processing` cuando arrancan dos instancias a la vez.
- **Idempotencia:** si `(nightly_export, target_date)` ya está `completed`, registra `status=skipped reason=duplicate` y no exporta ni lanza el pipeline. Un CSV existente nunca se reescribe.
- **Códigos de salida:** 0 completado, omitido o cancelado; 1 fallido; 2 configuración inválida (`TARGET_DATE` mal formada, hoy o futura, o falta el DSN).
- **Logs:** una línea por evento en stdout con hora UTC, nivel, nombre del trabajo, `status` y `target_date`; la salida del pipeline va a stderr.

Variables: `JOB_RUNNER_DATABASE_DSN` (rol de login miembro de `job_runner_writer` y `telemetry_reader`), las `BUSINESS_PERFORMANCE_SOURCE_DSN` y `BUSINESS_PERFORMANCE_REPORTING_DSN` del pipeline, `TARGET_DATE` opcional y, para pruebas, `NIGHTLY_EXPORT_PIPELINE_CMD` (otro comando de pipeline, con `{target_date}` y `{next_date}`) y `NIGHTLY_EXPORT_RAW_DIR`.

**Disparador:** el crontab del sistema, cada día a las 02:00 (`scripts/nightly_export.cron`), a través de `scripts/nightly_export.sh`, que se sitúa en la raíz del repositorio, carga `.env.nightly` (ignorado por git) y ejecuta el script con `uv`. Tests: `tests/jobs/`.

## `export_agent_traces.py`

Corre cada caso de `data/eval/agent/cases.json` con el agente LangGraph real (`services/agent`) y guarda el trace de cada corrida en `data/eval/agent/traces/`. Los evals del agente (`tests/pipelines/test_agent_evals.py`) comprueban esos archivos en lugar de llamar al modelo. Necesita Qdrant y `GEEKS_LLM_API_KEY`:

```sh
uv run --project data/pipelines python scripts/export_agent_traces.py
```

## `evaluate_rag_retrieval.py`

Evaluación de la recuperación del asistente comercial (RAG): Recall@3 de `data/eval/test-queries.json` contra la colección `trackflow_knowledge` de Qdrant, similitud de las preguntas fuera de alcance (con la que se eligió `min_score`) y, con `--answers`, las respuestas generadas con una comprobación de que cada cifra aparece en los chunks recuperados. Usa el entorno del pipeline y necesita Qdrant y `GEEKS_LLM_API_KEY`; termina con código 1 si Recall@3 baja del 80 % del BRIEFING. Salida en `data/eval/rag/`:

```sh
uv run --project data/pipelines python scripts/evaluate_rag_retrieval.py --setup --answers
```
