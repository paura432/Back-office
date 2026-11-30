# Validación del pipeline de desempeño de negocio

- `runs/` (no se versiona): resumen JSON de cada corrida, escrito por la task no crítica `export_eval_snapshot` de `data/pipelines/pipeline.py`. Si esa task falla, la corrida sigue `completed`.
- `evidence/`: comprobaciones del 2026-11-30 sobre el Supabase local, con el pipeline ya alineado con el BRIEFING de data pipelines (reporte semanal por almacén y cliente en `reporting.weekly_warehouse_client_performance`).

| Archivo | Qué muestra |
|---|---|
| `evidence/local-runs.txt` | (1) `python data/pipelines/pipeline.py` sobre la base `postgres` con los datos reales: ninguno de los cuatro eventos del BRIEFING se emite todavía, así que la semana del 23 de noviembre no tiene filas y los 8 estados de cobertura (2 almacenes × 4 eventos) salen `not_instrumented`. (2) y (3) Dos corridas sobre las cuatro semanas de noviembre en `telemetry_test` con eventos sintéticos: 231 eventos, 4 inválidos (sin cliente), 13 duplicados descartados y 24 filas; la segunda reutiliza `prepare_events` (`Cached`) y deja las 24 filas sin cambios. (4) Recuento independiente en SQL sobre `telemetry_events`: las 24 combinaciones almacén/cliente/semana coinciden con la tabla, sin diferencias |
| `evidence/weekly-2026-11-23.json` | `GET /reporting/weekly-warehouse-client-performance?week_start=2026-11-23` sobre `telemetry_test`: el contrato del BRIEFING (`week_start` y `entries`) |
| `evidence/api-manual-runs.txt` | `POST /reporting/pipeline-runs` contra la API local, un servidor de Prefect y el deployment `business-performance-weekly` servido: 202 con el `run_id`, 409 con el mismo `run_id` mientras estaba en marcha y 422 con una ventana de más de 13 semanas. Después, `GET /reporting/pipeline-runs/latest` con la corrida `completed`: inicio, fin, 116 registros procesados y 12 filas sin cambios |
| `evidence/dashboard-weekly-synthetic.png` | Dashboard `/reporting` del backoffice (build de producción) contra la API local leyendo `telemetry_test`: semana del 23 al 29 de noviembre, una tabla por KPI con los nombres del BRIEFING, una fila por cliente y una columna por almacén. Las cifras son las de `weekly-2026-11-23.json` |
| `evidence/dashboard-weekly-real.png` | El mismo dashboard contra la base `postgres` con los datos reales: explica que TrackFlow todavía no registra esos eventos, en vez de mostrar ceros |

Las capturas las hizo un script de Playwright (Chromium headless): las dos peticiones a `/api/reporting/*` respondieron 200, sin errores de consola y sin scroll horizontal a 1440 y a 390 px de ancho.

Los datos sintéticos están en la base `telemetry_test` (ver `data/raw/business_performance/README.md`), no son datos de producción.
