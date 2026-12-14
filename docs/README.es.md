# Carpeta `docs`

Esta carpeta contiene la **documentación transversal** del monorepo: guías de arquitectura, decisiones técnicas, convenciones, procesos, y cualquier material compartido entre aplicaciones, pipelines, agentes y workflows.

- **Propósito principal**: tener un punto único para la documentación “global” del proyecto (no específica de una sola app/agente).
- **Recomendación**: organiza la documentación por temas (arquitectura, despliegue, datos, seguridad, observabilidad, etc.) y mantén enlaces desde los READMEs de cada componente hacia estas guías.

## Base de conocimiento RAG

- [`rag/rag-design.md`](rag/rag-design.md): diseño del asistente comercial (Hito 7): proceso RAG, estrategia de chunking, prácticas de embeddings, elección de `min_score`, evaluación y capturas de la UI (`rag/screenshots/`).
- [`company-knowledge-base/`](company-knowledge-base/README.md): los cuatro documentos fuente del BRIEFING que indexa `setup()`, copiados tal cual del syllabus de 4Geeks.
