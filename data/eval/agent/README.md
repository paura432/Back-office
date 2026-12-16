# Evals del agente LangGraph

Evidencias del agente de `services/agent`, generadas el 14 de diciembre de 2026 con Qdrant 1.20.3 (Compose), la colección `trackflow_knowledge` (14 puntos), embeddings `pplx-embed-v1-0.6b`, generación `deepseek-v4-flash` y `min_score = 0.35`.

- `cases.json`: seis casos con la ruta de nodos esperada y los criterios sobre la respuesta, ligados a las reglas del BRIEFING: alta demanda, devoluciones internacionales, descuentos de almacenamiento, una tarifa con cifras, una pregunta fuera de alcance y una pregunta vacía.
- `traces/<caso>.json`: trace de una corrida real de cada caso, exportado con `scripts/export_agent_traces.py`. Es el mismo formato que `GET /agent/traces/{trace_id}`: pasos por nodo, chunks recuperados, respuesta y checkpoints.
- `eval_results.txt`: salida de `tests/pipelines/test_agent_evals.py` (43 passed).
- `http/trace-example.json`: trace leído por la API en Compose después de `POST /agent/query` con «¿Las devoluciones internacionales se aprueban automáticamente?» (200, 1,9 s).
- `http/trace-error-503.json`: trace de una corrida con Qdrant parado. Termina en `retrieve` con `knowledge_base_unavailable` y la API responde 503 sin detalles internos.

Para repetirlo desde la raíz, con Qdrant indexado y `GEEKS_LLM_API_KEY`:

```sh
uv run --project data/pipelines python scripts/export_agent_traces.py
uv run --project data/pipelines python -m pytest tests/pipelines/test_agent_evals.py
```

Las respuestas cambian un poco entre ejecuciones aunque `temperature=0`. Por eso los criterios son patrones y comprobaciones de cifras, no textos exactos.
