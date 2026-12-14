# Evaluación del RAG comercial

Salida de `scripts/evaluate_rag_retrieval.py --answers`, ejecutado el 14 de diciembre de 2026 contra Qdrant 1.20.3 (Compose) con la colección `trackflow_knowledge` recién indexada (14 puntos), embeddings `pplx-embed-v1-0.6b`, generación `deepseek-v4-flash` y `min_score = 0.35`.

- `retrieval_eval.json`: top-3 de cada pregunta de `../test-queries.json` con su similitud coseno, la posición del chunk esperado y el mejor chunk de cada pregunta fuera de alcance. Recall@3 = 14/14 (100 %), con y sin umbral; el chunk esperado sale siempre el primero. Preguntas fuera de alcance: mejor similitud entre 0,10 y 0,29, ninguna con chunks por encima del umbral.
- `answers.json`: respuesta generada para las 19 preguntas y las cifras de cada respuesta que no aparecen ni en los chunks recuperados ni en la pregunta (`unsupported_numbers`): ninguna.

Las respuestas varían ligeramente entre ejecuciones aunque `temperature=0`; las cifras de recuperación son deterministas para un mismo modelo de embeddings. Para repetirlo, desde la raíz y con `GEEKS_LLM_API_KEY` y Qdrant disponibles:

```sh
uv run --project data/pipelines python scripts/evaluate_rag_retrieval.py --setup --answers
```

El script termina con código 1 si Recall@3 con umbral baja del 80 % del BRIEFING. Diseño y elección del umbral: [`docs/rag/rag-design.md`](../../../docs/rag/rag-design.md) §3 y §5.
