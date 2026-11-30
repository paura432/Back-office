# Evidencias del trabajo nocturno (`scripts/nightly_export.py`)

Ejecuciones reales del 2026-11-30 contra el Supabase local (base `postgres`), con el envoltorio de cron (`scripts/nightly_export.sh`), el pipeline real y la migración `20261130120000_create_job_runs.sql` aplicada con `supabase migration up`. El rol de login del trabajo es miembro de `job_runner_writer`, `telemetry_reader` y `reporting_writer`; los DSN están en `.env.nightly`, que no se versiona.

| Archivo | Qué muestra |
|---|---|
| `evidence/run-success.log` | `TARGET_DATE=2026-11-06`: exporta 41 eventos, el pipeline termina y la fila pasa a `completed` (exit 0) |
| `evidence/run-duplicate.log` | La misma fecha otra vez: `status=skipped reason=duplicate`, sin exportar ni lanzar el pipeline |
| `evidence/run-concurrent-a.log`, `run-concurrent-b.log` | Dos instancias a la vez sobre el 2026-10-26 (la segunda, 0,3 s después): la primera completa y la segunda registra `status=cancelled reason=processing_lock`, sin crear fila |
| `evidence/run-failed.log` | Pipeline que falla a propósito (`NIGHTLY_EXPORT_PIPELINE_CMD` con un comando que sale con 1): la fila queda `failed` con el mensaje y el script sale con 1 |
| `evidence/run-default-yesterday.log` | Sin `TARGET_DATE`: procesa ayer en UTC (2026-11-29, sin eventos) |
| `evidence/job_runs.txt` | Las cuatro filas de `public.job_runs` tras esas ejecuciones; ninguna en `processing` ni en `pending` |
| `evidence/pipeline_runs.txt` | Las tres corridas del pipeline lanzadas por el trabajo, en `reporting.pipeline_runs`, cada una con la ventana de su día |
| `evidence/csv-excerpt-2026-10-26.csv` | Cabecera y primeras filas de `data/raw/telemetry_2026-10-26.csv` |

El pipeline aún calcula los KPIs de la versión anterior del diseño (el diseño basado en el BRIEFING está en el PR #15), por eso sus corridas dejan 12 filas `not_instrumented` por día. El trabajo nocturno no depende de qué KPIs calcule: solo lanza `data/pipelines/pipeline.py --start D --end D+1` y comprueba su código de salida.

Los tests automatizados están en `tests/jobs/test_nightly_export.py`: 21 tests (11 sin base de datos y 10 contra `telemetry_test`). Cubren también una base de datos inaccesible, una `TARGET_DATE` inválida, `SIGTERM` durante el pipeline, un CSV ya existente y una fila `processing` huérfana de más de 6 horas.
