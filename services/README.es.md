# Carpeta `services`

Esta carpeta contiene **todos los servicios backend** (APIs y workers en segundo plano) relacionados con la compañía para el proyecto transversal de AI Engineering.

Cada subcarpeta dentro de `services/` debe corresponder a **un servicio concreto** (por ejemplo `admin-api`, `data-processor-worker`) e incluir su propia documentación técnica y funcional.

- **Propósito principal**: centralizar toda la lógica backend, APIs y consumidores de colas que dan soporte a los casos de uso de la compañía.
- **Recomendación**: documenta en este archivo (o en sub-READMEs) los servicios que vayas añadiendo, su objetivo, tecnología usada y cómo ejecutarlos.

## Servicios actuales

`api/` es el servicio FastAPI de desarrollo (ver [api/README.md](api/README.md)).
`reporting/` no es un servicio aparte: contiene el router `/reporting` del
pipeline de desempeño de negocio, que monta `api/main.py`; su lógica está en
`data/pipelines/business_performance/`. Ver [reporting/README.md](reporting/README.md).

`job_runner/` tampoco es un servicio aparte: es el módulo que lleva el estado
`public.job_runs` de los trabajos nocturnos (`scripts/nightly_export.py`), que
corren como proceso propio desde el crontab del sistema, fuera de la API. Ver
[job_runner/README.es.md](job_runner/README.es.md).

`knowledge/` tampoco es un servicio aparte: contiene el router `POST /knowledge/query`
del asistente comercial (RAG), que monta `api/main.py`. Su lógica está en
`data/pipelines/rag.py` y `data/process/rag.py`; Compose añade el servicio `qdrant`
que necesita. Ver [knowledge/README.md](knowledge/README.md) y
[`docs/rag/rag-design.md`](../docs/rag/rag-design.md).

`agent/` tampoco es un servicio aparte: contiene el agente de soporte en LangGraph
(`POST /agent/query` y `GET /agent/traces/{trace_id}`), que monta `api/main.py`.
Sus nodos llaman a `retrieve()` y `generate_answer()` de `data/pipelines/rag.py`.
Ver [agent/README.md](agent/README.md).
