# `services/knowledge`

`POST /knowledge/query` of the TrackFlow sales knowledge assistant (milestone 7, RAG). It is not a separate service: `services/api/main.py` mounts this router, like `/reporting`. The router only validates the request and maps errors to HTTP; retrieval and generation live in `data/pipelines/rag.py` (`query()`), indexing in `data/process/rag.py`. Design: [`docs/rag/rag-design.md`](../../docs/rag/rag-design.md).

| Request | Response |
|---|---|
| `{"question": "..."}` (3 to 1000 characters, no other fields) | `200 {"answer": "..."}`: only the text written by the generation model, ending with a `Fuente:` line. Never chunks, similarity scores or Qdrant IDs |
| Invalid body | `422` |
| Qdrant or the 4Geeks LLM gateway unavailable, or `GEEKS_LLM_API_KEY` missing | `503 {"detail": "Knowledge base unavailable"}`; the reason only goes to the server log |

Configuration (see `.env.example`): `GEEKS_LLM_API_KEY`, `GEEKS_LLM_BASE_URL`, `RAG_EMBEDDING_MODEL`, `RAG_GENERATION_MODEL`, `RAG_MIN_SCORE`, `QDRANT_URL`. Tests: `services/api/tests/test_knowledge.py` (HTTP contract, `query()` replaced) and `tests/pipelines/test_rag.py` (pipeline).
