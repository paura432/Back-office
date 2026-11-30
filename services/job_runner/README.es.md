# `services/job_runner`

Estado de los trabajos nocturnos en `public.job_runs` (migración `services/api/supabase/migrations/20261130120000_create_job_runs.sql`). Toda la persistencia de `job_runs` vive aquí; `scripts/nightly_export.py` solo orquesta. Es un módulo Python, no un servicio HTTP: la API no lo monta y el trabajo corre como proceso aparte.

```
pending → processing → completed
                    ↘ failed
```

| Función | Transición / consulta |
|---|---|
| `create_run(job_name, target_date)` | Inserta una fila `pending` y devuelve su id |
| `mark_processing(run_id)` | `pending` → `processing` y `started_at`. Devuelve `False` si otra ejecución del mismo trabajo ya está en `processing` |
| `mark_completed(run_id)` | `processing` → `completed` y `finished_at` |
| `mark_failed(run_id, error_message)` | `pending` o `processing` → `failed`, con `finished_at` y el mensaje (recortado a 2.000 caracteres) |
| `has_processing_lock(job_name)` | ¿Hay alguna ejecución del trabajo en `processing`? |
| `has_completed_for_date(job_name, target_date)` | ¿Hay una ejecución `completed` para ese día? Clave de idempotencia: `(job_name, target_date)` |
| `fail_stale_runs(job_name, older_than)` | Pasa a `failed` las filas `pending`/`processing` más antiguas que `older_than`: las que deja un proceso que murió sin ejecutar su `finally` (`SIGKILL`, apagado de la máquina) |
| `get_run(run_id)` | Fila completa |

**El candado es el estado `processing`.** No hay tabla ni columna de candado. El índice único parcial `job_runs_one_processing_per_job` (`unique (job_name) where status = 'processing'`) lo hace atómico: si dos instancias consultan `has_processing_lock` a la vez, solo una consigue pasar su fila a `processing`. Cualquier otra transición que no parta del estado esperado lanza `JobRunError`.

`job_runs` no es `reporting.pipeline_runs`: `job_runs` registra la orquestación nocturna (exportación a CSV, subproceso del pipeline, candado e idempotencia por día); `pipeline_runs` registra las fases ETL de cada corrida del pipeline, y la escribe el propio pipeline.

Configuración: `JOB_RUNNER_DATABASE_DSN`, un rol de login miembro de `job_runner_writer` (select, insert y update en `job_runs`) y de `telemetry_reader` (para la exportación). Cada función abre una conexión corta en autocommit, así que cada transición queda confirmada en cuanto se hace. Tests: `tests/jobs/`.

> _English version: [README.md](./README.md)._
