# Base de conocimiento comercial de TrackFlow

Corpus del asistente comercial (Hito 7, RAG). Los cuatro documentos son copias literales de `content/contexts/00-general-contexts/trackflow/` del repositorio `4GeeksAcademy/ai-engineering-syllabus`, los que lista el BRIEFING `content/contexts/07-trainning-rag/trackflow-BRIEFING.es.md`:

| Archivo | `source_document` | Contenido |
|---|---|---|
| `trackflow-sla-delivery.es.md` | `sla-delivery` | SLA de entrega |
| `trackflow-returns-policy.es.md` | `returns-policy` | Política de devoluciones |
| `trackflow-carrier-coverage.es.md` | `carrier-coverage` | Cobertura de transportistas |
| `trackflow-storage-pricing.es.md` | `storage-pricing` | Tarifas de almacenamiento |

`setup()` (`data/process/rag.py`) indexa todo lo que hay en esta carpeta salvo este README, y falla si aparece un archivo que no sea uno de los cuatro. Si se edita un documento, hay que volver a ejecutar `setup()`. Diseño en [`docs/rag/rag-design.md`](../rag/rag-design.md).
