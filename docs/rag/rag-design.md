# Diseño del RAG comercial de TrackFlow

Hito 7 — RAG y Base de Conocimiento. Fuentes: el enunciado `ai-eng-milestone-rag-knowledge-base` y el BRIEFING `content/contexts/07-trainning-rag/trackflow-BRIEFING.es.md` del repositorio `4GeeksAcademy/ai-engineering-syllabus`.

## Qué resuelve

Los 8 account managers y comerciales de Miguel Torres responden una y otra vez las mismas preguntas de marcas cliente y prospectos: SLA de entrega, devoluciones, transportistas por zona y tarifas de almacenamiento. El asistente responde esas preguntas como lo haría un vendedor de TrackFlow en una llamada, con los datos exactos de la documentación estándar y sin prometer condiciones que no estén en ella.

La respuesta siempre la redacta un modelo de generación a partir de los fragmentos recuperados. Ni el endpoint ni la UI devuelven nunca fragmentos, puntuaciones ni IDs de Qdrant.

## 1. Proceso RAG

```mermaid
flowchart TD
  D[docs/company-knowledge-base] --> S[setup]
  S --> C[14 chunks]
  C --> E1[embed]
  E1 --> Q[(trackflow_knowledge)]
  U[UI /knowledge] --> A[POST /knowledge/query]
  A --> QY[query]
  QY --> R[retrieve]
  R --> E2[embed pregunta]
  E2 --> Q
  Q -->|payloads ≥ min_score| R
  R --> G[generate_answer]
  G --> L[LLM de generación]
  L --> A
```

1. **Corpus.** Los cuatro documentos de la sección 2 del BRIEFING están copiados tal cual de `content/contexts/00-general-contexts/trackflow/` a `docs/company-knowledge-base/` (ver su [README](../company-knowledge-base/README.md)).
2. **`setup()`** (`data/process/rag.py`) lee esa carpeta, divide cada documento en chunks (§2), calcula el vector de cada uno con `embed()` y hace un upsert en la colección `trackflow_knowledge`, el nombre exacto del BRIEFING. Si la colección no existe la crea; si existe con otra dimensión u otra métrica, la recrea.
3. **Idempotencia: IDs deterministas.** El ID de cada punto es `uuid5("trackflow/<source_document>/<chunk_index>")`. Repetir `setup()` sobrescribe los mismos 14 puntos, y los que ya no salen del corpus (por ejemplo, si un documento se acorta) se borran al final. Hemos preferido esto a borrar y recargar la colección para que no haya un momento en que esté vacía mientras la API sigue respondiendo.
4. **Payload** de cada punto, con los campos de la sección 3 del BRIEFING: `company` (`trackflow`), `source_document` (`sla-delivery`, `returns-policy`, `carrier-coverage` o `storage-pricing`, sacado del nombre del archivo), `section`, `language` (`es`), `chunk_index` (posición del chunk dentro de su documento, desde 0) y `text` (el chunk que entra en el prompt).
5. **`retrieve(query, k=5, min_score=0.35)`** (`data/pipelines/rag.py`) embebe la pregunta con el mismo `embed()`, pide a Qdrant los `k` vecinos más cercanos y descarta los que quedan por debajo de `min_score`. Devuelve dicts planos con el payload. Puede devolver menos de `k` resultados, o ninguno.
6. **`generate_answer(question, context)`** arma el prompt (§4) y llama al modelo de generación. Si el contexto llega vacío, también llama al modelo, con el marcador explícito de que no hay fragmentos, para que sea él quien diga que no tiene información.
7. **`query(question)`** es literalmente `generate_answer(question, retrieve(question))`. Es la única función que usa la API. Un agente posterior puede llamar a `retrieve()` y a `generate_answer()` como dos pasos separados sin recuperar dos veces.
8. **`POST /knowledge/query`** (`services/knowledge/router.py`) recibe `{"question": "..."}` (de 3 a 1000 caracteres; los campos extra dan 422), llama a `query()` y devuelve `{"answer": "..."}`. Si Qdrant o el gateway fallan, o falta su configuración, responde `503 {"detail": "Knowledge base unavailable"}`; el motivo concreto solo va al log del servidor.
9. **UI** `/knowledge` del backoffice (§6).

No usamos LangChain, LlamaIndex ni ningún otro framework de orquestación: solo el SDK de Qdrant y el SDK de OpenAI apuntando al gateway de 4Geeks.

## 2. Estrategia de chunking

Los cuatro documentos son cortos (entre 1.000 y 1.250 caracteres), tienen un único título `#` y ningún subtítulo. Cada regla de negocio está en su propio párrafo o lista, separada por líneas en blanco, y algunas líneas están cortadas a mano a mitad de frase. Por eso troceamos de forma jerárquica, por unidades semánticas y no por tamaño fijo:

1. **Encabezados.** Primero se separa por encabezados Markdown. Ahora mismo solo hay títulos `#`, pero un futuro documento con `##` saldría con un chunk por subsección, con esa sección en `section`.
2. **Bloque de párrafo o lista.** Dentro de cada sección, la unidad es el bloque entre líneas en blanco. Las líneas cortadas a mano se vuelven a unir y cada elemento de lista queda en su propia línea. Un chunk nunca corta una frase ni separa una condición de su regla: por ejemplo, «Si un país cae por debajo del 90% durante dos meses consecutivos… compensación del 5%» queda entera en el mismo chunk que el SLA del 90 %.
3. **Introducciones.** Un bloque que termina en `:` («TrackFlow trabaja con transportistas distintos según el país:») no responde nada por sí solo, así que se une al bloque siguiente.
4. **Sección.** `section` es el título del documento. Si el bloque empieza con una etiqueta corta del propio texto, se añade como subsección: «Política de Devoluciones › Ventana de devolución estándar», «Cobertura de Transportistas › España (Zaragoza)».
5. **Chunk autocontenido.** El texto de cada chunk empieza por su `section`, para que el chunk se entienda solo tanto al embeberlo como al leerlo en el prompt.

Resultado: 14 chunks de 164 a 542 caracteres, entre 24 y 90 palabras cada uno.

| Documento | Chunks | Qué contiene cada uno |
|---|---|---|
| `sla-delivery` | 3 | tipos de servicio y plazos · SLA del 90 % y compensación del 5 % · alta demanda (Black Friday, Navidad, Rebajas) |
| `returns-policy` | 5 | proceso e inspección · ventana de 30 días · quién paga el envío de vuelta · devoluciones internacionales (gestión manual) · TrackFlow no revende |
| `carrier-coverage` | 3 | Estados Unidos (UPS, FedEx, DHL) · España (SEUR, MRW, locales) · selección por el sistema y excepciones de Carlos Vega |
| `storage-pricing` | 3 | tarifas, periodo de gracia y larga duración · reporte de antigüedad · tarifa preferencial solo con Miguel Torres |

Todos los documentos superan el mínimo de 3 chunks del BRIEFING. No hemos usado solapamiento porque ninguna regla cruza de un bloque a otro. Un documento entero en un solo vector habría mezclado reglas distintas y empeorado la precisión de la búsqueda.

## 3. Prácticas de embeddings

| | Valor |
|---|---|
| Gateway | `https://llm.4geeks.ai/v1` (compatible con la API de OpenAI), con la API key LLM de estudiante de 4Geeks |
| Modelo de embeddings | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b`: es el único modelo de embeddings que lista `GET /v1/models` del gateway |
| Modelo de generación | `madrid-spain/openrouter/deepseek/deepseek-v4-flash`, con `temperature=0` |
| Dimensión | 1024 |
| Métrica en Qdrant | coseno. El modelo devuelve vectores sin normalizar (norma ≈ 4,9 en la prueba); con distancia coseno, Qdrant los normaliza al guardarlos (norma 1,0 en los 14 puntos), así que la norma no influye |
| `min_score` | 0,35 (variable `RAG_MIN_SCORE`) |

- **Dos modelos distintos.** Los dos IDs se configuran por separado (`RAG_EMBEDDING_MODEL` y `RAG_GENERATION_MODEL`). `get_settings()` falla si alguien los iguala.
- **Un solo `embed()`.** La misma función embebe los chunks al indexar y la pregunta al consultar, así que los dos vectores salen del mismo modelo y del mismo preprocesado.
- **Preprocesado.** Antes de embeber, `normalize_text()` colapsa espacios y saltos de línea y quita los extremos. No pasamos a minúsculas ni quitamos tildes: el modelo es multilingüe y las tildes forman parte del texto.
- **Cómo elegimos `min_score`.** Lo afinamos con `scripts/evaluate_rag_retrieval.py` sobre `data/eval/test-queries.json`. Ese set tiene 14 preguntas con su chunk esperado y 5 que la documentación no responde: tres sin relación con TrackFlow y dos cercanas («¿Tenéis almacén en Lisboa?», «¿Ofrecéis seguro de mercancía…?»).
  - Las preguntas fuera de alcance puntúan entre 0,10 y 0,29 contra su mejor chunk.
  - El chunk correcto puntúa entre 0,43 y 0,79, y siempre sale primero.
  - 0,35 queda en medio de ese hueco: deja pasar todas las respuestas correctas y deja sin contexto las 5 preguntas fuera de alcance, que responden «No tengo esa información…».
  - Además, recorta del prompt los vecinos poco relacionados (los que puntúan entre 0,25 y 0,35).
  - El margen por abajo es pequeño: la pregunta peor puntuada, «¿Qué pasa con el inventario que lleva más de seis meses sin moverse?», saca 0,43 porque el documento habla de «180 días». Si al añadir preguntas o documentos alguna respuesta correcta cae por debajo de 0,35, hay que repetir la evaluación antes de subir el umbral.

## 4. Prompt de generación: voz y restricciones del BRIEFING

El system prompt (`SYSTEM_PROMPT` en `data/pipelines/rag.py`) pone al modelo en el papel de **account manager de TrackFlow que atiende a una marca cliente o prospecto en una llamada comercial**: responde en español, con un tono profesional, cercano y directo, y en un párrafo corto. Sus reglas:

1. Solo puede usar el CONTEXTO.
2. Tiene que copiar cifras, porcentajes, tarifas, monedas y plazos tal cual, y no puede calcular cifras nuevas.
3. Si no hay información, lo dice («No tengo esa información en la documentación estándar de TrackFlow»). Si la pregunta es sobre TrackFlow, ofrece consultarlo con el equipo; si no tiene relación, solo dice que queda fuera.
4. Cualquier descuento de almacenamiento o tarifa preferencial requiere la aprobación de Miguel Torres, y las excepciones de transportista u otras condiciones no documentadas requieren aprobación.
5. Nunca garantiza el SLA en fechas de alta demanda declaradas.
6. Nunca describe las devoluciones internacionales como automáticas.
7. Cierra con una línea `Fuente: <sección>`, que hace la respuesta trazable al documento. La UI muestra esa línea aparte.

La regla «no calcules cifras nuevas» la añadimos tras la primera evaluación. Ante «¿Qué pasa con el inventario de más de seis meses?», el modelo respondía «27 USD y 24 EUR» aplicando él mismo el 150 %. El BRIEFING no permite cifras que no estén en los chunks, y además la frase del documento («una tarifa… del 150% sobre la tarifa estándar») se puede leer como el 150 % de la tarifa o como un 150 % adicional. Con la regla nueva, el modelo explica la regla tal como está escrita. Esa ambigüedad del documento fuente no la resolvemos nosotros.

## 5. Evaluación

`data/eval/test-queries.json` tiene 14 preguntas que cubren los cuatro documentos. Dos son sobre picos de demanda (Black Friday y Rebajas de enero). Cada pregunta trae su chunk esperado y una frase literal de ese chunk; un test comprueba que esa frase sigue estando en ese chunk.

Resultado de la última evaluación (`data/eval/rag/retrieval_eval.json`, 14 de diciembre de 2026):

| Métrica | Resultado | Umbral del BRIEFING |
|---|---|---|
| Recall@3 (top-3 sin umbral) | 14/14 = 100 % (el chunk correcto sale siempre el 1.º) | ≥ 80 % |
| Recall@3 con `min_score = 0,35` | 14/14 = 100 % | ≥ 80 % |
| Preguntas fuera de alcance con algún chunk ≥ 0,35 | 0/5 | — |
| Respuestas con cifras que no están en su contexto | 0/19 (`data/eval/rag/answers.json`) | 0 (faithfulness) |

La comprobación de faithfulness es automática pero sencilla: extrae los números de cada respuesta y comprueba que aparezcan en los chunks recuperados o en la pregunta. Además hemos leído las 19 respuestas, donde se ven las tres restricciones del BRIEFING:

- el descuento de 60 m³ remite a Miguel Torres;
- el Black Friday no tiene garantía de SLA y se avisa del 40 % adicional;
- la devolución de Estados Unidos a España se gestiona a mano con el equipo de Sofía Ramos.

## 6. Endpoint y UI

- `POST /knowledge/query` está en `services/knowledge/` y lo monta `services/api/main.py`, igual que `/reporting`. El esquema de respuesta (`KnowledgeAnswer`) solo tiene `answer`, y un test lo comprueba sobre el OpenAPI.
- `retrieve()` registra en el log del servidor, con nivel INFO, los documentos, posiciones y puntuaciones recuperados. La API no configura hoy el logging INFO de sus loggers de aplicación (tampoco el de `trackflow.http`), así que en Compose solo se ven los errores (`knowledge_unavailable reason=...`).
- La página `/knowledge` del backoffice (`uis/backoffice/app/knowledge/`) tiene:
  - un campo de pregunta y cuatro preguntas de ejemplo sacadas del BRIEFING;
  - un estado de carga que desactiva el botón;
  - la respuesta, con su línea de fuente aparte;
  - un estado de error con «Reintentar». Un 503, un fallo de red o un 200 sin texto se muestran como error, nunca como una respuesta vacía;
  - modo claro y oscuro según el sistema (`prefers-color-scheme`).
  - El backoffice no tenía modo oscuro; la página define sus propios colores a partir de los del design system existente.
  - La página está en español porque el asistente y el corpus lo están (`language: es`); el resto del backoffice sigue en inglés.

Capturas tomadas con Playwright sobre `next build` + `next start`, con la API y Qdrant de Compose y respuestas reales del gateway: [claro](screenshots/knowledge-answer-light.png), [oscuro](screenshots/knowledge-answer-dark.png) y [error 503](screenshots/knowledge-error.png).

## 7. Cómo ejecutarlo

```sh
# 1. Variables en .env (no versionado): GEEKS_LLM_API_KEY y, si hace falta, los modelos (ver .env.example)
docker compose up -d qdrant

# 2. Indexar (idempotente) desde la raíz
uv run --project data/pipelines python -m data.process.rag

# 3. Evaluar Recall@3 y, con --answers, generar y revisar las respuestas
uv run --project data/pipelines python scripts/evaluate_rag_retrieval.py --answers

# 4. API + UI
docker compose up -d --build api ui     # http://localhost:3001/knowledge
curl -X POST localhost:8000/knowledge/query -H 'Content-Type: application/json' \
  -d '{"question":"¿Cuál es la ventana de devolución estándar?"}'

# Tests (sin Qdrant ni gateway: Qdrant en memoria y LLM simulado)
uv run --project data/pipelines --extra dev python -m pytest tests/pipelines/test_rag.py
```

| Variable | Por defecto | Uso |
|---|---|---|
| `GEEKS_LLM_API_KEY` | — (obligatoria) | API key LLM de 4Geeks (My Profile › Resources). Nunca el session token |
| `GEEKS_LLM_BASE_URL` | `https://llm.4geeks.ai/v1` | Gateway |
| `RAG_EMBEDDING_MODEL` / `RAG_GENERATION_MODEL` | los dos modelos de §3 | Tienen que ser distintos |
| `RAG_MIN_SCORE` | `0.35` | Umbral de similitud coseno |
| `QDRANT_URL` / `QDRANT_API_KEY` | `http://localhost:6333` / — | En Compose la API usa `http://qdrant:6333` |

## 8. Límites y pendientes

- **Solo español.** El BRIEFING pide los documentos `.es.md`. Para atender en inglés habría que indexar también los `.en.md` (el payload ya lleva `language`) y elegir el idioma en el prompt.
- **Set de evaluación pequeño.** 14 preguntas escritas por nosotros a partir del BRIEFING: confirman que el umbral funciona en este corpus, pero no lo garantizan con preguntas reales de los comerciales.
- **Sin autenticación.** El endpoint no tiene autenticación, como el resto de la API (las rutas de auth siguen siendo stubs 501), y cada pregunta consume presupuesto del gateway.
- **Sin memoria de conversación.** Cada pregunta se responde por separado, sin el contexto de las anteriores.
