# TrackFlow — Progress

## Estado inicial

- Repositorio `paura432/Back-office`, rama `feature/agent-memory-bank`, creada desde `main` actualizado.
- Working tree limpio al comenzar.
- Repositorio en fase de plantilla/estructura; no había website, backoffice ni backend implementados.

## Infraestructura creada

- Memory Bank inicial: `projectbrief.md`, `techContext.md` y este `progress.md`.
- `AGENTS.md` con protocolo de inicio de sesión, cambios y commit.
- Regla de estructura del repositorio en `/.agents/rules/trackflow-repository-structure.md`.
- Skill de revisión pre-commit en `/.agents/skills/pre-commit-review/SKILL.md`.

## Aplicaciones implementadas

- **Website público** en `uis/website/`: Vite + TypeScript vanilla y CSS, con portada corporativa, servicios, operación internacional de Los Ángeles y Zaragoza, y llamada a la acción. Contenido público derivado de `CONTEXT.md`; no se muestran personas, información operativa interna ni métricas inventadas.
- Website: `npm install` correcto; `npm run build` correcto; smoke test HTTP de `/` respondió 200 y cargó el HTML y módulo de interfaz esperados.
- Website: revisión pre-commit PASS; commit `83c118f`.
- **Backoffice** en `uis/backoffice/`: aplicación independiente con layout administrativo y datos de contexto, sin backend ni telemetría conectados. El dashboard muestra las áreas y ubicaciones documentadas, prioridades del contexto y aviso de que no hay datos live.
- Backoffice: `npm install` y `npm run build` correctos; smoke test HTTP de `/` respondió 200 y el módulo muestra las áreas/localizaciones previstas. Revisión pre-commit PASS; commit `341dca7`.
- **Backend:** no implementado ni incluido en el alcance de esta fase.

## Entrega del hito AI-ready

- Infraestructura de agentes terminada: Memory Bank de negocio y técnico, protocolo `AGENTS.md`, regla de estructura de alcance repository-wide y skill reutilizable de revisión pre-commit.
- Website corporativo terminado en `uis/website/`, basado en el contexto documentado de TrackFlow.
- Backoffice de operaciones terminado en `uis/backoffice/`, con contenido de contexto y sin backend ni datos operativos en vivo.
- Infraestructura AI-ready: **COMPLETED**.
- Website: **COMPLETED**; build verificado en esta fase con `npm run build`: **PASS**.
- Backoffice: **COMPLETED**; build verificado en esta fase con `npm run build`: **PASS**.
- Capturas de entrega: **READY** — `docs/screenshots/trackflow-website.png` y `docs/screenshots/trackflow-backoffice.png` (PNG reales de 1920 × 1032).
- Hito: **READY FOR PR** desde `feature/agent-memory-bank` hacia `main`. No hacer merge sin autorización.

## Fase 2 Docker #infra-40 (historico, 2026-10-09)

Estado independiente del hito anterior: trabajo en `feature/infra-40-containerization`
de `paura432/Back-office`. Rama/remoto confirmados; working tree limpio al comenzar.
No se modifica main, no se crea PR y no se hace merge.

- Bootstrap corregido para omitir `uv sync` sin proyecto valido y usar `services/api` cuando procede. Siete escenarios probados: ausencia, TOML invalido, nombre vacio, proyecto API, fallback, prioridad de raiz y lock congelado. Sincronizacion real de la API con `--frozen`: PASS.
- API minima implementada: FastAPI `/health` con `{"status":"ok"}`, pyproject y lock con transitivas/hashes. No hay endpoints de negocio.
- Dockerfiles y dockerignore de `uis` y `services`; Compose con un `ui` para dos Vite y un `api` con Uvicorn reload. Fuentes montadas, dependencias instaladas automaticamente y `node_modules` aislados por aplicacion.
- `.env` local sin secretos e ignorado; `.env.example` con puertos. Defaults verificados sin archivo local; puertos solo loopback. Proxy `/api` probado en ambos frontends; DNS `api` probado desde `ui`.

### Verificacion real

| Comprobacion | Resultado |
| --- | --- |
| `docker run --rm hello-world` | PASS |
| `docker compose config` y defaults sin `.env` | PASS |
| `docker compose build` | PASS, ambas imagenes |
| `docker compose up -d`, healthchecks y `docker compose ps` | PASS, ambos healthy |
| Website 3000 y backoffice 3001 | HTTP 200 |
| API 8000 `/health` | HTTP 200, payload exacto |
| `/api/health` por ambos Vite | HTTP 200, payload exacto |
| DNS y HTTP interno `api:8000` desde `ui` | PASS |
| Recarga Vite | PASS, eventos WebSocket HMR y CSS modificado en ambos |
| Recarga Uvicorn | PASS, cambio de payload detectado sin recrear contenedor |
| `npm run build` de ambos frontends dentro de `ui` | PASS |
| Logs sin errores criticos antes de fallo controlado | PASS |
| Fallo controlado de un Vite | PASS, supervisor detiene `ui` con salida no cero 143 |
| Apagado normal SIGTERM | PASS, `ui` y `api` salen con codigo 0 |
| `docker compose down` | PASS, sin contenedores del stack ni red restantes |

Los cambios temporales de HMR se retiraron; los estilos originales y el payload
final de `/health` estan restaurados. Los volumenes de dependencias se conservan
deliberadamente tras `down`.

### Pendientes y alcance

- **GAP Next.js: OPEN.** El enunciado exige/menciona Next.js; la implementacion real usa Vite. Se requiere decidir migracion o aceptar Vite por separado. No hay cumplimiento total mientras ese GAP siga abierto.
- Backend funcional de negocio, autenticacion, persistencia y despliegue productivo no forman parte de esta fase.
- Documentacion tecnica actualizada con comandos, networking, bootstrap y limites. Commit y publicacion se verifican en el historial de la rama; no se crea PR ni se hace merge.

## Cierre Next.js y evidencias #infra-40 (2026-10-09)

- Rama `feature/infra-40-containerization`, HEAD inicial `b12f289`; migracion local existente preservada. Website/backoffice pasan a Next.js 16.4.0, React 19.3.0 y TypeScript App Router sin redisenar.
- Se corrigio el bloqueo de HMR desde loopback mediante origenes localhost/127.0.0.1/Codespaces. Contenido, CSS, menu movil y responsive conservados.
- Pruebas ejecutadas: hello-world, config/build/up con espera/ps; HTTP 200 en ambas interfaces, API y dos rewrites; DNS interno; builds Next.js de ambas apps: PASS.
- Comparacion Playwright de seis pantallas 1440/390/320 px: 0.0000% de diferencia de pixeles, texto/enlaces/secciones iguales, interacciones y ausencia de errores JavaScript: PASS.
- Recarga automatica verificada con cambios temporales de paginas y payload API, sin reiniciar contenedores. Probes retirados. No se afirma conservacion universal de estado React: algunos cambios recargan el documento.
- Cinco PNG del usuario extraidos de `trackflow_infra40_evidencias.zip` manteniendo `docs/screenshots/`, sin regenerar ni modificar capturas. ZIP/PNG CRC, decodificacion, dimensiones, SHA-256 y bytes contra ZIP: PASS. No se sobrescriben capturas previas.
- Capturas build/compose/fastapi: 1920 x 1032; website/backoffice: 1920 x 1140. Indice y alcance real en `docs/README.md`, enlazado desde README ingles y espanol.
- Builds y Compose repetidos tras incorporar evidencias: PASS. GAP Next.js **RESUELTO**. API de negocio, auth, persistencia y produccion permanecen fuera del alcance.
- Cierre real: cinco endpoints HTTP 200, logs sin errores criticos, terminacion supervisada de un Next.js con salida `ui` no cero, rearranque healthy y SIGTERM normal con salida 0 en `ui`/`api`: PASS. `docker compose down` elimina contenedores y red; los volumenes se conservan.
- Revision y publicacion finales consultables en el historial de la rama. No crear PR ni hacer merge.
## Auditoría documental de serialización (2026-10-22)

- En `feature/serialization-audit` se completó la auditoría de Fase 1 en `docs/serialization-audit.md`: 31 rutas de aplicación (15 ✅, 16 ⚠️, 0 ❌) y cuatro rutas FastAPI de documentación integradas (sin `response_model` de aplicación). La tabla detalla entradas, schemas declarados, estado ejecutable, consumidores y riesgos.
- Se confirmó que `/health` es la única respuesta de éxito; las otras 30 rutas de aplicación responden 501. Los frontends no contienen consumidores HTTP de negocio. No se modificaron API, schemas, contratos, tests, dependencias ni despliegue.
- `git diff --check` pasó y el inventario estático concuerda con 31 decoradores y 31 `response_model`. No se pudieron ejecutar pytest/runtime: el entorno no tiene FastAPI, uv, pytest ni Docker.
- Publicación de esta fase: commit `docs: audit backend serialization` y push de `feature/serialization-audit`, sin despliegue ni PR/merge.

## Cierre de implementación auditoría de serialización (2026-10-23)

- Se integró `origin/main` en `feature/serialization-audit`, conservando la API PostgreSQL (`db.py`), `/health`, `/status`, los routers y la auditoría local; se reconciliaron los conflictos de `main.py`, `pyproject.toml` y esta bitácora sin descartar las entradas de ambas ramas.
- `/status` usa `StatusResponse{status: operational|degraded}` explícito y conserva la comprobación `SELECT 1`; nunca responde con DSN/credenciales. Los demás endpoints de negocio/auth continúan como stubs 501; no se agregó lógica ni éxito de negocio.
- Se fijaron runtime/dependencies de tests, se regeneró `services/api/uv.lock` con uv 0.6.17 y se verificó instalación `uv sync --frozen --extra dev`.
- Se añadieron pruebas HTTP/OpenAPI, filtrado de campos señuelo y comportamiento PostgreSQL mock. Suite: 90 passed, 0 failed, 0 skipped. Cobertura final `app`, `main.py`, `db.py`: 100% (404 statements). Todas las 32 rutas APIRoute tienen response_model; `/health` y `/status` con referencias OpenAPI explícitas.
- `docs/serialization-audit.md` describe criterios, evidencia, límites y bloqueos; README de servicios reconciliados con main.
- PR/commits finales quedan pendientes de revisión completa de diff conforme al protocolo pre-commit.

## Auditoría de caching (2026-10-23)

- Nueva rama `feature/caching-optimisation` creada desde `main` (`43b845b`); el árbol de trabajo estaba limpio. No se implementó caché ni optimizaciones de frontend.
- `CACHING_REPORT.md` documenta stack, inventario de 20 GET de aplicación (2 funcionales y 18 stubs 501), dependencias actuales/hipotéticas, frecuencias configuradas y desconocidas, referencias Lighthouse históricas, propuestas condicionales de TTL/clave/ámbito/invalidación y rutas que no deben cachearse.
- Las medianas frontend disponibles pertenecen a la auditoría anterior en `audit/before/` y `audit/after/`; no se pudieron repetir en este entorno. No hay latencia backend por endpoint ni tráfico/datos operativos disponibles. No se creó ni ejecutó un seeder porque el backend de negocio y sus tablas no existen; producción no se consultó ni alteró.
- Añadida instrumentación pasiva de duración HTTP en `services/api/main.py`, que registra método, plantilla de ruta, status y ms sin URL raw, params ni payload. Test de log añadido en `services/api/tests/test_timing.py`; compileall y `git diff --check` pasan. No se pudo ejecutar pytest/build/Compose/Lighthouse por ausencia de uv, pytest, FastAPI, Node/npm y Docker.
- En el checkout inicial de `main` se encontraron marcadores de conflicto en los seis archivos UI indicados; en una revisión posterior de `feature/caching-optimisation` se reconciliaron esos archivos y, con autorización, ambos `src/styles.css`. Los builds siguen pendientes de ejecución porque falta `npm`.
- En el momento de registrar esta nota histórica, la publicación estaba pendiente. El cierre de la revisión, los commits y el estado actual de publicación se documentan en la sección posterior correspondiente.

## Revisión de caching y reconciliación UI (2026-10-23)

- En `feature/caching-optimisation` se verificó HEAD `dacd066` sincronizado con `origin/feature/caching-optimisation` y árbol limpio antes de comenzar esta revisión. Se revisó el historial: el commit incluye informe, middleware y test de timing. No se confundió con la base `main` (`43b845b`).
- Reconciliados los seis archivos UI solicitados: README, layout y page de website y backoffice. Website conserva `SiteHeader` como Client Component y la página como Server Component; se mantienen `BrandMark`/`DecorativeArrow`, metadata, viewport y fuentes vía `next/font`. Backoffice conserva `BackendStatus` (fetch inicial + polling configurado cada 15 s), flechas SVG y contenido estático. Las guías locales quedaron alineadas con los layouts.
- Durante la búsqueda se hallaron marcadores adicionales en `uis/website/src/styles.css` y `uis/backoffice/src/styles.css`. Tras autorización explícita se eliminaron las secciones duplicadas de estilos y Google Fonts, manteniendo la variante con variables `next/font`, media queries y estilos del indicador. En total hay ocho archivos UI modificados, seis pedidos + dos CSS necesarios para desbloquear la compilación.
- No se implementaron lazy loading, `useMemo` ni caching TTL: no hay componentes pesados/cálculos costosos demostrables y 18 GET de negocio son 501; `/health` y `/status` no deben ocultar estado atrasado. El checklist 4Geeks permanece pendiente, con evidencia y razones en `CACHING_REPORT.md`.
- Checks: `python3 -m compileall -q services/api/main.py services/api/tests/test_timing.py` PASS; `git diff --check` PASS; búsqueda global de marcadores UI sin resultados; el proveedor de errores no reporta errores en los cuatro TSX revisados. Los dos `npm run build` (website y backoffice) y `uv run --frozen --extra dev pytest -q` se intentaron y quedaron bloqueados porque no existen `npm` ni `uv` en PATH; tampoco hay `node_modules`/`.venv`. No se instalaron herramientas, ni se alteraron dependencias/locks. Lighthouse/Compose no ejecutados.
- El informe ahora distingue los resultados de esta revisión de los Lighthouse históricos, enumera checks pendientes y marca los requisitos de práctica como no implementados/no justificados. No hubo acceso a producción, seed, PR, merge ni despliegue.
- La revisión se publicó en el commit `24f73e5` (UI y documentación/progreso juntos) y el branch estaba sincronizado con `origin/feature/caching-optimisation` al verificarlo. Los checks de build/tests runtime siguen bloqueados por las herramientas ausentes; no se abrió PR, no se hizo merge ni despliegue. Dictamen de esta revisión: NO-GO para abrir PR como entrega completa hasta ejecutar builds/tests en entorno equipado y resolver la discrepancia con el checklist 4Geeks.

## Cierre práctica Caching (2026-10-26)

- Sustituye el dictamen NO-GO anterior. Con autorización expresa, `/inventory/items`, `/inventory/items/{sku}`, `/inventory/alerts` y `POST /inventory/movements` funcionan sobre PostgreSQL local de Compose, con gate `APP_ENV` development/test + `INVENTORY_DEMO_ENABLED`. Caché TTL in-process de 30 s, claves por lectura y filtros normalizados, invalidación total tras movimiento.
- Corregidos dos fallos que solo aparecían contra PostgreSQL real: `ON CONFLICT (seed_key)` sin el predicado del índice parcial (`InvalidColumnReference`) y filtros `%s IS NULL` sin tipo (`IndeterminateDatatype`, HTTP 500 sin filtros). Añadidos tests de regresión.
- Verificado con Docker local: seeder ×2 idempotente (12 ítems, 22 movimientos, sin duplicados, movimientos ajenos conservados); hit/miss, TTL a 28 s/30,5 s, invalidación, aislamiento de filtros y 404 fuera de desarrollo por HTTP real. pytest 122 passed; builds website/backoffice PASS (con aviso de vulnerabilidad de Next.js 16.4.0, sin actualizar).
- Benchmark real (200 llamadas/fase, salida en `audit/caching/`): items mediana 28,1/10,1 ms → 0,043/0,036 ms; alerts 22,3/9,8 ms → 0,022/0,019 ms. Lazy loading/`useMemo` no aplicados con justificación en `CACHING_REPORT.md`.

## Cierre de entrega Backend Serialization Audit (2026-10-23)

- Se recuperó el inventario individual de 31 endpoints de `12feda2` y se integró
	sin retirar la evidencia actual; se agregó `/status` para completar las 32
	rutas de aplicación. El documento distingue 2 rutas funcionales (`/health`,
	`/status`) y 30 stubs HTTP 501; también contabiliza las cuatro rutas framework
	de documentación por separado.
- Se retiró `services/api/.coverage` del índice Git y se añadió `**/.coverage` a
	`.gitignore`; el archivo local ignorado puede regenerarse al ejecutar coverage.
- Verificación reproducible con uv 0.6.17 desde `services/api`: `uv sync
	--frozen --extra dev --check` → “Would make no changes”; `pytest --collect-only`
	→ 91 casos; suite/cobertura → **91 passed, 0 failed, 0 skipped; 100% (404/404
	statements)** en `app`, `main.py`, `db.py`. Incluye ambos casos parametrizados
	`operational` y `degraded` de `/status`.
- La validación final confirma 32/32 `APIRoute.response_model`, OpenAPI para
	`/health` y `/status`, respuestas HTTP ASGI esperadas y exclusión de password,
	hash, salt, reset token y metadata no contratada. UI inspeccionada: backoffice
	consume `/api/status`; no se encontraron consumidores de rutas de negocio.
- Limitaciones: los 30 endpoints de negocio/auth continúan en 501; no hay
	autenticación ni autorización, ORM o payloads de negocio exitosos. La conexión
	PostgreSQL se prueba con mock; no se afirma conexión a una base real.
- Revisión pre-commit, commits/push y PR de entrega: pendientes al registrar esta
	actualización. No hacer merge ni despliegue.

## Auditoria de rendimiento frontend (2026-10-14)

- Rama `feature/frontend-performance-audit`, creada desde `origin/main` actualizado (`9d0561b`); working tree limpio antes del ejercicio.
- Fase 1: ambos frontends compilaron para produccion con Next.js 16.4.0 dentro de la imagen Docker existente. Se iniciaron con `next start`; HTTP 200 en website y backoffice. Lighthouse 12.8.2 / Chromium Headless 141.0.7390.37: 3 informes JSON/HTML por escenario (website/backoffice, desktop/mobile), 12 runs, resultados en `audit/before/`; capturas de filmstrip y viewport guardadas. Navegador, emulacion, versiones, resultados y mediana registrados. No se modifico codigo de aplicaciones antes de la linea base.
- Medianas Lighthouse iniciales (Performance/A11y/Best Practices/SEO): website desktop 99/95/96/100, website mobile 92/95/93/100; backoffice desktop 100/95/96/100, backoffice mobile 94/95/93/100. Medianas LCP/CLS/TBT/TTFB y cada ejecucion en `audit/before/summary.json` y reports.
- Smoke Playwright: ambos roots HTTP 200. Website no excede 412 px; backoffice mide 417 px de scroll width a 412 px. Lighthouse observa `/favicon.ico` 404. El baseline medido tiene TBT no cero solo en mobile; TBT no equivale a INP.
- Fases 2-6 pendientes al registrar esta nota. No hay optimizaciones ni mejoras finales declaradas.

## Retirada de `@import` de fuentes (2026-10-16)

- En `feature/frontend-performance-audit` se eliminó el `@import` duplicado de Google Fonts en `uis/website/src/styles.css` y `uis/backoffice/src/styles.css`. Los enlaces de `app/layout.tsx` siguen siendo el único origen de esas familias.
- Remedición con la misma metodología Lighthouse, sin otros cambios de aplicación: las peticiones de CSS de fuentes y de woff2 no bajaron; las medianas de CLS no cambiaron. No hay mejora demostrada. Evidencia en `audit/after-fonts/`. `audit/before/` no se alteró.
- El menú del website pasó a `uis/website/app/site-header.tsx`. La página vuelve a ser Server Component. Build de producción y prueba de apertura/cierre/teclado: PASS. Capturas desktop y móvil idénticas al baseline. Lighthouse posterior no muestra mejora reclamable.
- En backoffice, a 412 px desbordaba `article.team-card` (borde derecho 416.5 px, `scrollWidth` 417). Se redujo solo su padding horizontal a 6 px bajo 460 px. Tras el cambio, `scrollWidth` es 412 y el texto no se recorta. La captura móvil difiere un 2.98 % por ese padding. Performance móvil mediana 93 frente a 94; no se declara mejora.

## Cierre final auditoría rendimiento (2026-10-20)

- Rama `feature/frontend-performance-audit`, HEAD `add4e1bc2052b7c0c8edef37f917f5b86965e128`.
- **Builds verificados:** Backoffice (Next.js 16.4.0) y website compilan correctamente con `next/font/google` (DM_Sans, DM_Mono, Manrope) y `font-display: swap`. TypeScript y compilación: PASS.
- **Lighthouse:** No se pudieron re-ejecutar por falta de Docker Engine y Chromium en el entorno. Los informes existentes en `audit/after/` reflejan el estado tras las correcciones de fuentes, navegación y overflow (commits `07dc18f` + `645896f` + `90042a4`), pero anteriores a `add4e1b`. `audit/before/` se conserva intacto.
- **REPORT.md:** Creado con comparativa antes/después, LCP, CLS, TBT, puntuaciones, correcciones aplicadas, reutilización y conclusiones. No se inventan mejoras.
- **AUDIT.md:** Actualizado: tabla de alcance final, correcciones aplicadas con estado ✅/⚠️/❌, evidencia por fase y pendientes documentados.
- **next/font pendiente de remedición:** Documentado como limitación. Los builds compilan correctamente.
- **git diff --check:** PASS (sin errores de whitespace).
- **git status:** `AUDIT.md` modificado, `REPORT.md` nuevo, `memory-bank/progress.md` actualizado.

## Diseño del plan de telemetría (2026-10-26)

- Rama `feature/telemetry-design` creada desde `main` actualizado (`c1550f9`), árbol limpio. Solo diseño: sin instrumentación, endpoints ni infraestructura.
- **Bloqueo:** `empresa-BRIEFING.md` no existe en el repositorio ni en el workspace. Las métricas obligatorias del BRIEFING no se verificaron; se usan métricas candidatas de `CONTEXT.md` y la etiqueta `core_candidate` (Núcleo\*).
- `docs/telemetry/telemetry-plan.md` y `docs/telemetry/event-schemas.json` (JSON Schema 2020-12): 39 eventos en 10 categorías; 11 núcleo candidato y 28 adicionales; 7 con disparador disponible hoy, 5 en demo local, 13 sobre stubs 501 y 14 futuros; 15 `stream` y 24 `batch`. Sobre de 8 campos con allowlist cerrada por evento y nombres de propiedad prohibidos.
- Validación con `jsonschema` 4.10.3: esquema válido, correspondencia 1:1 Markdown/JSON/enum, nombres, requeridos, privacidad y casos negativos: PASS. No hay tests/build aplicables a documentación.
- Contradicciones de `CONTEXT.md` conservadas: nombre del CEO, lista de transportistas y qué almacén usa cada SGA.

## Captura de telemetría en frontend (2026-10-26)

- Rama `feature/telemetry-frontend-capture` creada desde `main` (`6b6bdec`, que ya incluye el plan mergeado en #6). `empresa-BRIEFING.md` sigue sin existir: métricas obligatorias no verificadas.
- API: `POST /telemetry/events` valida lotes con modelos Pydantic generados desde una copia del contrato (`services/api/app/schemas/event-schemas.json`, idéntica a `docs/` por test) y devuelve `{"received": N}`. Rechazo atómico con 422. Sin almacén: los eventos aceptados solo se registran en el log. Hay 34 rutas de aplicación.
- Backoffice: `src/services/telemetry.ts` (`track`, cola, flush a 30 s/20 eventos, `sendBeacon`, 3 reintentos con backoff) y `app/telemetry-reporter.tsx`. Instrumentados `page_viewed`, `frontend_error_occurred` (también en `BackendStatus`) y `web_vitals_measured`; 36 pendientes con su motivo en `docs/telemetry/frontend-capture.md`.
- Verificado: pytest 148 passed; `node:test` 7 passed; typecheck y build PASS. Con un script de Playwright sobre Chromium 156 comprobamos lotes con 200, el reintento tras un 503 inyectado con los mismos `eventId`, una caída real de la API y el envío por beacon, sin errores de contrato ni fugas de PII. Las capturas de DevTools (también automatizadas) están en `docs/telemetry/evidence/`.
- Pendiente: persistencia y deduplicación en el servidor, adopción de `X-Request-Id` en el middleware, instrumentar el website y el aviso de seguridad de Next.js 16.4.0.

## Almacenamiento de telemetría (2026-10-26)

- Rama `feature/telemetry-storage` creada desde `main` (`e8f096a`, con #7 mergeado). `empresa-BRIEFING.md` sigue sin existir: métricas obligatorias no verificadas.
- Supabase: migración `services/api/supabase/migrations/20261026190259_create_telemetry_events.sql` con `public.telemetry_events` de 8 columnas (`event_id` PK, `event_type`, `timestamp`, `service`, `session_id`, `user_id`, `request_id` y `tags` JSONB con las propiedades más `schemaVersion`). Índices sobre `timestamp`, `event_type` y GIN sobre `tags`. Triggers que bloquean UPDATE/DELETE/TRUNCATE. RLS forzado, sin permisos para `anon`/`authenticated`/`service_role` y rol `telemetry_writer` con solo INSERT. Las 8 columnas se derivaron del sobre del contrato porque el enunciado no está en el repo.
- Ningún proyecto remoto de Supabase accesible es de TrackFlow: la migración solo está aplicada en el Supabase local (CLI 2.122.0, `project_id` `trackflow-back-office`).
- API: `POST /telemetry/events` valida cada evento con `TypeAdapter(TelemetryEvent)`, rechaza los inválidos uno a uno y guarda los válidos en un único `insert … on conflict do nothing` (`app/services/telemetry_store.py`). Responde `{"received","stored","rejected"}`; los duplicados se calculan como `received − stored − rejected`. Un lote malformado da 422; un fallo de BD o la falta de `TELEMETRY_DATABASE_DSN` dan 503 sin guardar nada. El frontend no cambia.
- Verificado: pytest 178 passed contra el Supabase local (158 passed y 20 skipped sin la BD de test); `supabase db lint` sin errores; backoffice 7 tests, typecheck y build PASS. Con un script de Playwright, el flujo backoffice → FastAPI → Supabase local guardó 5 eventos técnicos reales, con un 503 real (Postgres pausado) y su reintento con el mismo `eventId`. Ningún flujo existente emite eventos de negocio. Evidencias en `docs/telemetry/storage.md` y `docs/telemetry/evidence/storage-*`.
- Pendiente: proyecto Supabase de desarrollo autorizado, pasar `TELEMETRY_DATABASE_DSN` en Compose (con el stack de Compose el endpoint responde 503), procedimiento de retención, pool de conexiones, eventos de negocio desde backend y `X-Request-Id` en el middleware.

## Evento de negocio desde backend (2026-11-06)

- En `feature/telemetry-storage` (PR #8). Alcance acordado: solo cerrar `inventory_movement_recorded`; los demás eventos backend, el `X-Request-Id` en el middleware, el website y la DSN en Compose quedan fuera. `empresa-BRIEFING.md` sigue sin existir.
- `POST /inventory/movements` emite `inventory_movement_recorded` con `BackgroundTasks` tras el commit del movimiento (`emit_event` y `request_id_from` en `app/services/telemetry_store.py`). Valida contra el contrato; `requestId` = `X-Request-Id` válido o uno nuevo; 404/409/422 no emiten. Un fallo de telemetría no afecta al movimiento: aviso `telemetry_emit_failed` y evento descartado sin reintento.
- Verificado: pytest 187 passed contra Supabase local (166 passed y 21 skipped sin BD). Se corrigió `test_storage_failure_returns_503_and_stores_nothing`, que solo fallaba la conexión si el rol se llamaba `trackflow_api_local`. Flujo real con `docker compose run` puntual (sin tocar `docker-compose.yml`): 4 movimientos confirmados, 3 eventos guardados, 0 para 404/409/422 y, con Supabase pausado, 201 en 16 ms sin evento. Evidencia en `docs/telemetry/storage.md` y `docs/telemetry/evidence/business-event-checks.txt`. Frontend sin cambios.
- Pendiente: resto de eventos backend con disparador real, `X-Request-Id` en el middleware, reintento o cola para eventos del backend, DSN en Compose, Supabase remoto, retención, pool y lectura de datos.

## Contraste con el enunciado de almacenamiento (2026-11-06)

- El usuario pegó en la sesión el enunciado de 4Geeks "Telemetría de tu compañía – Almacenamiento" (no está en el repo). El código cumple los criterios de evaluación; el PR #8 ya tiene el título pedido, el JSON del lote mixto y la confirmación de que el frontend no cambió.
- Añadida la captura pedida: `docs/telemetry/evidence/storage-supabase-table.png` (Table Editor del Supabase local, 8 filas reales: 5 técnicas de la backoffice y 3 de negocio del backend), enlazada en `storage.md` y en el PR.
- Documentado en `storage.md` y en el PR: la backoffice no tiene módulo de inventario, así que la entrada/salida de la Fase 3 se registró por API; y `TelemetryEvent` es una unión discriminada sin `.model_validate()`, por eso se valida con `TypeAdapter(...).validate_python`.
- Decisiones abiertas del usuario: (1) `tags` guarda `schemaVersion`, que no está en el allowlist, y el enunciado dice "solo las claves del allowlist"; (2) en la página faltan las tablas de "estructura" y "contrato" de `telemetry_events`, así que las 8 columnas no se han contrastado; (3) el README de la plantilla indica que el briefing de la empresa va en `CONTEXT.md`, posible equivalente de `empresa-BRIEFING.md`, sin confirmar. Contradicción conservada: `CONTEXT.es.md` sitúa TrackFlow en "México + España" y `CONTEXT.md` en "Estados Unidos y España".
- Pendiente para entregar: aprobación y merge del PR #8 a `main`.

## Reporte técnico de telemetría (2026-11-06)

- Rama `feature/telemetry-report` sobre `main` (`5e812d7`, con el PR #8 ya mergeado). Enunciado de 4Geeks "Telemetría de tu compañía – Reporte técnico" pegado en la sesión (no está en el repo). `empresa-BRIEFING.md` sigue sin existir.
- Decisiones del usuario: rol lector aparte (`telemetry_reader`, solo SELECT, con su propia DSN `TELEMETRY_READ_DATABASE_DSN`); métricas solo con los eventos que ya se emiten (sin instrumentar `api_request_*`); pipeline en `services/api/app/telemetry/analysis.py` en lugar de `services/telemetry/` (el contenedor solo monta `services/api`); dashboard mínimo en el backoffice; PR contra `main` sin merge.
- Pipeline pandas con cuatro métricas: `events_per_day`, `error_rate_per_day` (sesiones con error / sesiones), `frontend_errors_per_day` y `web_vitals_per_day` (mean, p75, poor_rate). `GET /telemetry/report` acepta `start_date`/`end_date` (7 días por defecto, máximo 90, 422/503) y cachea 60 s por combinación con `TTLCache`. Dependencia nueva: `pandas==3.1.1` (lock regenerado con uv 0.6.17). Migración `20261106183444_create_telemetry_reader.sql` aplicada en local con `migration up` (sin reset) y en `telemetry_test`.
- Backoffice: página `/telemetry` (tablas y barras CSS, periodo visible y selector de fechas), enlace en la barra lateral y `routeTemplate` con `/telemetry`.
- Datos reales: de 8 a 46 filas con un script de Playwright sobre el backoffice (cinco sesiones y una caída real de la API que generó un `frontend_error_occurred`). Muestras JSON, captura y registro en `docs/telemetry/evidence/report-*`.
- Verificado: pytest 224 passed con BD de test (194 passed, 30 skipped sin ella); `supabase db lint` sin errores; backoffice 7 tests, typecheck y build PASS. Caché real: 90,8 ms → 1,2 ms con la misma combinación y recálculo tras 61 s. Detalle en `docs/telemetry/report.md`.
- Pendiente: métrica de autenticación (auth es stub 501), latencia y errores de la API (`api_request_*`), DSN de lectura y escritura en Compose, Supabase remoto, pool de conexiones y caché que no serialice periodos distintos.

## Diseño del pipeline de desempeño de negocio (2026-11-06)

- Rama `feature/business-pipeline-design` desde `origin/main` (`745502d`, con #8 y #9 mergeados). Enunciado de 4Geeks «Hito — Diseño de un Pipeline de Desempeño de Negocio (Parte 1 de 3)» pegado en la sesión (no está en el repo). Solo diseño: sin código de orquestación, esquema `reporting` ni endpoints.
- **Bloqueo:** el `company-BRIEFING.md` de data pipelines no existe en el repo, en ninguna rama ni en la web. Entregable, audiencia, frecuencia y KPIs se toman de `CONTEXT.md` (informe ejecutivo semanal de los lunes a las 07:00) y la tabla de destino `reporting.executive_kpis_daily` es un nombre provisional. Todo lo que depende del BRIEFING está en la primera tabla de `data/pipelines/PIPELINE_DESIGN.md`.
- Diseño: KPIs diarios (`shipments_total`, `on_time_delivery_rate`, `shipping_cost_total`, `shipping_cost_per_kg`, `return_rate`, `customer_satisfaction_avg`) guardados como numerador/denominador por día UTC × país (× transportista/moneda); dedupe por `eventId` en la ingesta y por clave natural en la transformación; un día por transacción con upsert e histórico por trigger; huella `md5` de 35 días para detectar eventos tardíos (no hay hora de ingesta); estados `ok`/`no_activity`/`capture_gap`/`not_instrumented`; log en `reporting.pipeline_runs` y checkpoint en `reporting.pipeline_run_days`; Prefect con `business_performance_flow`, siete tasks, `Secret` blocks y deployment diario a las 04:00 UTC con `concurrency_limit=1` y advisory lock; endpoints `/reporting/pipeline/status`, `POST /reporting/pipeline/runs` y `/reporting/kpis` que importan de `data/pipelines/business_performance/entrypoints.py`.
- Hoy ningún evento fuente de esos KPIs se emite (futuros o stubs 501): con los datos actuales todos saldrían `not_instrumented`.
- Verificado: el diagrama Mermaid renderiza sin errores (mermaid 11 en Chromium headless), las tablas Markdown tienen columnas consistentes, los enlaces relativos existen y `git diff --check` pasa. No hay tests ni build aplicables a un documento.
- Publicación: commit `feat: add business performance pipeline design document`, push y PR hacia `main`, sin merge. El usuario pidió publicar con el nombre provisional porque el BRIEFING no forma parte de lo mergeado.
- Pendiente: BRIEFING de data pipelines; autorizar cómo llegan `services/reporting/` y `data/pipelines/` al contenedor (Compose solo monta `services/api`) y Prefect como dependencia de `data/pipelines`.

## Implementación del pipeline de desempeño de negocio (2026-11-06)

- Rama `feature/business-pipeline` desde `origin/main` (`14731c3`, con el diseño #10 mergeado). Enunciado de 4Geeks «Hito — Pipeline de Desempeño de Negocio Resiliente (Parte 2 de 3)» pegado en la sesión (no está en el repo). El `company-BRIEFING.md` sigue sin existir: KPIs, audiencia y nombre de la tabla de destino (`reporting.executive_kpis_daily`, provisional) siguen siendo los de la Parte 1.
- Decisiones del usuario: Compose monta `services/reporting` y `data` en solo lectura bajo `/repo` con `PYTHONPATH=/repo` (opción 1 de §5.3); disparo manual con `run_deployment` sobre el deployment `business-performance-daily`; publicar con commit, push y PR sin merge.
- Código: `data/pipelines/pipeline.py` (flow, 8 tasks y CLI), `data/pipelines/business_performance/` (`config`, `storage`, `entrypoints`, `synthetic`), `data/process/business_kpis.py` (pandas puro), `services/reporting/` (router y modelos) y la migración `20261106193654_create_reporting_schema.sql` (aplicada con `migration up` en local y a mano en `telemetry_test`).
- Resiliencia: reintentos 3 (10/60/300 s) solo con `OperationalError` en las tasks de BD; `transform_kpis` cacheada 1 h con clave por contenido; `check_quality` y `export_eval_snapshot` no críticos con `return_state=True`; carga idempotente día a día con upsert, borrado de obsoletos e histórico; candado `pg_try_advisory_lock`; log en `reporting.pipeline_runs` y checkpoint en `pipeline_run_days`.
- Dependencias: Prefect 3.4.5 en `data/pipelines` (nuevo proyecto uv, lock con uv 0.6.17) y `prefect-client==3.4.5` en la API (baja transitivas: websockets 17.2→15.0.1, packaging 26.3→25.0, python-dateutil 4.0.0→2.9.0.post0). 3.4.5 es la última compatible con `fastapi==0.115.12`; se limitan `pydantic-settings<2.11`, `fastapi==0.115.12` y `sqlalchemy<2.1` (con 2.1 el scheduler no crea las corridas del cron) y se añade `importlib-metadata` (lo exige `prefect server start`).
- Verificado: `data/pipelines` 32 passed (23 puros + 9 del flow contra `telemetry_test`); API 252 passed con base de test (28 nuevos de `/reporting`). Dos corridas reales sobre `postgres`: 84 filas `not_instrumented`, la segunda `Cached` y todo `unchanged`. Extremo a extremo con API local, `prefect server` y `--serve` sobre 751 eventos sintéticos: 202/409/503, cifras semanales iguales a un recuento independiente, evento tardío con `revision = 2` e histórico, caída real de Postgres reintentada. Compose: build y `api` healthy con las rutas nuevas (503 sin DSN). Evidencias en `data/eval/business_performance/`.
- Pendiente: BRIEFING de data pipelines, emisión real de los eventos fuente, DSN de reporting y `PREFECT_API_URL` en Compose, worker/servidor de Prefect desplegado, autenticación del disparo manual y dashboard de la Parte 3.

## Subflows, tests y dashboard del pipeline de negocio (2026-11-13)

- Rama `feature/business-pipeline-subflows` desde `main` (`dfd59c3`). El PR #11 (Parte 2) se mergeó a `main` el 2026-11-13 con confirmación del usuario.
- **Bloqueo:** el enunciado de la Parte 3 no está en el repo ni se ha pegado en ninguna sesión; el 13 de noviembre se volvió a pegar el de la Parte 2. El alcance se ha tomado de lo que anuncian los enunciados de las Partes 1 y 2 (las etapas pasan a subflows; el dashboard consume `GET /reporting/kpis`). La ubicación de los tests, la validación de propiedades y el contenido del dashboard no están contrastados con ningún enunciado. El usuario pidió entregar así. El `company-BRIEFING.md` sigue sin existir.
- Decisiones del usuario: mergear #11 y partir de `main`; en Compose, solo pasar `REPORTING_READ_DATABASE_DSN` (sin valores en el repo); no hacer el flow de backfill; entregar la Parte 3 con el bloqueo documentado.
- Código: `business_performance_flow` coordina cinco subflows en `data/pipelines/pipeline.py`, con los modelos `KpiSourceEvents` y `ExecutiveKpis` entre ellos; una task por KPI sobre funciones puras de `data/process/business_kpis.py`, que ahora validan cada propiedad contra `docs/telemetry/event-schemas.json`; caché de 1 h en `prepare_kpi_events`. Tests movidos a `tests/pipelines/` (con `test_pipeline.py` y `test_subflows.py` nuevos). Dashboard `/reporting` en `uis/backoffice` con helpers en `src/services/reporting.ts`. Documentado en `PIPELINE_DESIGN.md` §10 y en los README de cada carpeta.
- Verificado contra el Supabase local: `tests/pipelines` 54 passed con `telemetry_test` (45 passed y 9 skipped sin base de test); API 252 passed con base de test; backoffice 13 tests `node:test`, typecheck y build PASS con la ruta `/reporting`; dos corridas reales de `python data/pipelines/pipeline.py` (cinco subflows `Completed`, 84 filas `not_instrumented`, la segunda con `prepare_kpi_events` en caché y todo `unchanged`); dashboard de extremo a extremo con un script de Playwright, con eventos sintéticos de `telemetry_test` y con los datos reales. La captura sacó dos defectos, ya corregidos: una tabla de cuatro columnas se cortaba y los recuadros de la última semana no avisaban de los días sin calcular. Evidencias en `data/eval/business_performance/evidence/` (`subflows-local-runs.txt`, `dashboard-reporting-*`).
- Observado y sin tocar: `test_report_endpoint_over_real_storage` (reporte de telemetría, PR #9) falla de forma intermitente con la base de test porque elige un día al azar de 2099 en una tabla sin borrados; `next build` se detiene una de cada dos veces con el aviso de seguridad de Next.js 16.4.0 y termina bien al repetirlo; el servidor temporal de Prefect (SQLite) registró `database is locked` al crear algún task run sin que las corridas fallaran.
- Pendiente: contrastar con el enunciado de la Parte 3 cuando esté disponible, BRIEFING de data pipelines, emisión real de los eventos fuente, `PREFECT_API_URL` en Compose, servidor de Prefect desplegado, autenticación del disparo manual, flow de backfill y actualización de Next.js.

## Pronóstico de ventas con un modelo de regresión (2026-11-23)

- Rama `feature/sales-forecast-model` desde `main` (`ef98b4f`). Enunciado pegado en la sesión: «Predicción de Ventas con un Modelo de Regresión» (módulo Modelos de regresión y series temporales). En el syllabus esa versión ya no existe: está «Predicción de Ventas con Feature Engineering de Series de Tiempo» (`ai-eng-sales-forecasting-timeseries`), que añade features causales de lag/rolling/calendario, la descomposición y un segundo test. Se implementa esta última, que cubre todo lo de la captura. El BRIEFING de este proyecto sí existe (`content/contexts/sales-forecasting/trackflow/trackflow-BRIEFING.es.md`), junto con el dataset.
- Código: dataset en `data/raw/trackflow_sales.csv` (copia sin cambios); funciones pandas puras en `data/process/sales_forecast_features.py`; `scripts/train_sales_forecast.py` con dependencias inline (`uv add --script`) y `train_sales_forecast.py.lock`, sin `pyproject.toml` en la raíz; resultados y explicación de métricas en `data/eval/sales_forecast/`; tests en `tests/pipelines/test_sales_forecast.py`.
- Modelo: Random Forest (500 árboles, `random_state=42`) sobre ingresos relativos a la media de los 12 meses anteriores, porque los árboles no extrapolan por encima del nivel de 2016-2023. Banda del 80 % a partir del error fuera de bolsa. «K2 Score» se interpreta como el test K² de D'Agostino sobre residuos, la definición de la solución de referencia del syllabus.
- Resultados sobre 2024-2025 (predicción mes a mes): MSE 2,14e9 EUR², RMSE 46.241 EUR (3,56 % del ingreso medio), MAPE 3,13 %, Gini 0,918, K² 0,23 (p = 0,89), PSI del target escalado 0,16, banda con 22/24 meses dentro. Referencia «mismo mes del año anterior»: RMSE 7,17 %.
- Verificado: `uv run scripts/train_sales_forecast.py` termina sin errores y reproduce los archivos de `data/eval/sales_forecast/`; `tests/pipelines` 57 passed y 9 skipped (sin base de test). Se introdujeron dos fugas a propósito (rolling sin `shift(1)`, lag desplazado) y los tests fallaron en ambos casos.
- Pendiente o no medible: el PSI de la mezcla Los Ángeles/Zaragoza que pide el BRIEFING no se puede calcular porque el dataset solo trae la fila `consolidated`.

## Evaluación del modelo de regresión de ventas (2026-11-23)

- PR #13 (pronóstico de ventas) mergeado a `main` (`bde9b03`) con confirmación del usuario. Rama `feature/regression-model-eval` desde ese `main`. Enunciado pegado en la sesión: «Evaluación de un Modelo de Regresión» (módulo Evaluar un modelo entrenado), igual que `ai-eng-evaluating-regression-model` del syllabus.
- Código: `scripts/evaluate_sales_forecast.py` (dependencias inline y `.lock`; importa `make_model`/`RF_PARAMS`, que se han extraído de `train_sales_forecast.py` sin cambiar sus salidas), `time_series_folds` en `data/process/sales_forecast_features.py` (equivalente a `TimeSeriesSplit` sin scikit-learn), `tests/pipelines/test_sales_forecast_cv.py`, reporte en `data/eval/evaluation_report.md` y curva en `data/eval/learning_curve.png`.
- Diagnóstico: **overfitting moderado**. RMSE de train 2,06 % frente a validación 4,34 % ± 0,74 (5 folds de un año, 2019-2023), con el error de train por debajo del ruido de la serie (2,58 %). La curva de validación se aplana (3,62 % con 72 meses). Acción propuesta, no aplicada: quitar `lag_1/2/3_rel` y `rolling_std_12_rel` (validación 3,88 % ± 0,43); regularizar con hojas más grandes empeora. Métrica principal: RMSE, por los meses de fallo grande frente al SLA del 90 % con compensación del 5 %. Esa asimetría de costes es una deducción del documento de SLA del syllabus, no un dato del BRIEFING.
- Verificado: `tests/pipelines` 62 passed y 9 skipped; dos fallos introducidos a propósito (un fold que solapa y un rolling hacia el futuro) hacen fallar los tests nuevos; `train_sales_forecast.py` reproduce byte a byte sus salidas tras el refactor.
- Pendiente: el enunciado pide que el test pase en CI, pero el repositorio no tiene CI (no hay `.github/workflows`) y añadirlo necesita autorización. También aplicar la acción correctiva en un PR aparte y medirla una vez sobre 2024-2025.

## Trabajo nocturno de telemetría (2026-11-30)

- Enunciado «Procesos en Segundo Plano» (`ai-eng-cronjobs`, ticket DEV-53) pegado en la sesión, junto con la solución de referencia del syllabus. Rama `feature/nightly-export-cronjob` desde `main` (`777e0c2`); se entrega en este monorepo, como pide el enunciado.
- Código: migración `20261130120000_create_job_runs.sql` (`public.job_runs` con `target_date` obligatorio, índices `(job_name, target_date)` y `(job_name, status)`, índice único parcial de una fila `processing` por trabajo, RLS y rol `job_runner_writer`); `services/job_runner/` (transiciones y consultas de estado); `scripts/nightly_export.py` (CSV de backup en `data/raw/`, pipeline como subproceso con `--start D --end D+1`, `TARGET_DATE`, logs UTC); `scripts/nightly_export.sh` y `scripts/nightly_export.cron` (crontab del sistema a las 02:00); tests en `tests/jobs/`.
- Decisiones: el candado es el estado `processing` y el índice único parcial lo hace atómico; `SIGTERM` deja la fila en `failed`; las filas `pending`/`processing` de más de 6 h se cierran como `failed` al arrancar; `TARGET_DATE` de hoy o futura se rechaza; los CSV y el log del cron no se versionan.
- Verificado: `tests/jobs` 21 passed contra `telemetry_test` (los 19 iniciales, tres veces seguidas; 11 passed y 10 skipped sin base de datos); `tests/pipelines` sin cambios (62 passed, 9 skipped sin base de test). Ejecuciones reales sobre `postgres` con el pipeline real: éxito, duplicado, dos instancias a la vez, fallo forzado y fecha por defecto. Evidencias en `data/eval/nightly_export/`.
- La migración se aplicó en local con `supabase migration up` y a mano en `telemetry_test`. Rol de login local nuevo `trackflow_nightly_local`; sus DSN están en `.env.nightly` (ignorado).
- Pendiente: instalar la entrada en el crontab del usuario (el clasificador de permisos no dejó hacerlo desde la sesión). Tras mergear #15 y #17, `main` se fusionó en esta rama (conflictos solo en `tests/README.md` y este archivo) y el trabajo se volvió a ejecutar con el pipeline del BRIEFING.

## Diseño del pipeline rehecho sobre el BRIEFING (2026-11-30)

- El profesor rechazó la Parte 1 (#10): el BRIEFING de data pipelines sí existe en el syllabus de 4Geeks (`content/contexts/06-telemetry-data-pipelines/data-pipelines/trackflow-BRIEFING.es.md`), no en el monorepo. Rama `feature/business-pipeline-design-briefing` desde `main` (`777e0c2`).
- `data/pipelines/PIPELINE_DESIGN.md` reescrito: reporte semanal por almacén y cliente (Thomas y Ana), KPIs de volumen de entrada, throughput de salida, frecuencia de quiebre de stock y tasa de discrepancia; eventos `inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered` e `inventory_discrepancy_detected`; tabla `reporting.weekly_warehouse_client_performance` con el DDL del BRIEFING; endpoints `GET /reporting/weekly-warehouse-client-performance`, `GET /reporting/pipeline-runs/latest` y `POST /reporting/pipeline-runs`. Se mantiene la arquitectura (Prefect con subflows, upsert idempotente por semana, huella de 5 semanas, `pipeline_runs`, `pipeline_run_weeks`, candado). Deployment semanal `0 4 * * 1` UTC.
- Contradicciones documentadas: tres de los cuatro eventos no existen en `event-schemas.json` (`inventory_stock_low_detected` es el equivalente de `stock_threshold_triggered`), el contrato usa `los-angeles` y el BRIEFING `los_angeles`, y no hay `client_id` en ningún modelo. Campo aditivo propuesto: `order_id` en las órdenes.
- Verificado: diagrama Mermaid renderizado sin errores (mermaid en Chromium headless), tablas con columnas consistentes, enlaces relativos existentes y `git diff --check`. No hay tests ni build aplicables a un documento.
- Pendiente: el código de las Partes 2 y 3 en `main` implementa la versión anterior (§9 del diseño lista qué cambia); alinear el contrato de telemetría y emitir los cuatro eventos.

## Pipeline alineado con el BRIEFING de data pipelines (2026-11-30)

- Rama `feature/weekly-warehouse-client-pipeline` desde la rama del diseño corregido (`feature/business-pipeline-design-briefing`, PR #15). Enunciados de las Partes 2 y 3 leídos en el syllabus (`ai-eng-milestone-data-pipeline-build` y `ai-eng-milestone-data-pipeline-enhancement`); el de la Parte 3 no se había visto antes.
- Código: migración `20261130140000_create_weekly_warehouse_client_performance.sql` (tabla exacta del BRIEFING, histórico por trigger, `pipeline_run_weeks`; retira `executive_kpis_daily`, su histórico y `pipeline_run_days`; renombra `last_completed_week` y `late_weeks_detected`); `data/process/weekly_performance.py` (sustituye a `business_kpis.py`); `data/pipelines/pipeline.py` con cinco subflows (`extract_weekly_performance_events`, `compute_weekly_performance`, `check_weekly_performance_quality`, `load_weekly_warehouse_client_performance`, `export_weekly_performance_snapshot`); deployment `business-performance-weekly` los lunes a las 04:00 UTC; endpoints del BRIEFING en `services/reporting/` (`GET /reporting/weekly-warehouse-client-performance`, `GET /reporting/pipeline-runs/latest`, `POST /reporting/pipeline-runs`), que sustituyen a los tres anteriores; dashboard `/reporting` con una tabla por KPI, cliente por almacén.
- Decisiones: ventanas en semanas ISO completas (`--start D --end D+1` recalcula la semana de D, compatible con el trabajo nocturno); throughput por `order_id` distinto si llega; `los-angeles` se normaliza a `los_angeles`; cobertura por almacén con el latido de eventos que llevan `tags.warehouse`; el endpoint semanal no añade campos al contrato del BRIEFING.
- Verificado: `tests/pipelines` 64 passed con `telemetry_test`; API 220 passed y 30 skipped (telemetría sin DSN de test); backoffice 16 tests, typecheck y build; corrida sobre datos reales sin filas y cobertura `not_instrumented`; 24 filas sintéticas iguales a un recuento independiente en SQL; disparo manual 202/409/422 con Prefect servido; dashboard con Playwright. Dos fallos introducidos a propósito en la transformación hicieron fallar los tests. Evidencias en `data/eval/business_performance/`.
- Roles locales nuevos: `trackflow_reporting_reader_local` (reporting_reader); DSN locales del pipeline y de sus tests en `.env.pipeline` (ignorado). La migración se aplicó con `supabase migration up` en `postgres` (con la de `job_runs` de la otra rama copiada temporalmente para que el CLI viera el historial) y a mano en `telemetry_test`.
- Pendiente: alinear el contrato de telemetría con los cuatro eventos del BRIEFING y emitirlos (hoy no hay `client_id` en ningún modelo); comentario de `docker-compose.yml` que cita §5.3 del diseño anterior.

## RAG y base de conocimiento (2026-12-14)

- Enunciado «Hito — RAG y Base de Conocimiento» (`ai-eng-milestone-rag-knowledge-base`) pegado en la sesión, igual al del syllabus. BRIEFING `content/contexts/07-trainning-rag/trackflow-BRIEFING.es.md` (asistente para los account managers de Miguel Torres, colección `trackflow_knowledge`, Recall@3 ≥ 80 %, restricciones de alta demanda, devoluciones internacionales y descuentos). Rama `feature/rag-knowledge-base` desde `main` (`aa9c482`).
- Código: corpus copiado tal cual en `docs/company-knowledge-base/`; `data/process/rag.py` (`embed`, chunking por bloques de párrafo/lista, `setup` idempotente con IDs uuid5); `data/pipelines/rag.py` (`retrieve`, `generate_answer`, `query`); `POST /knowledge/query` en `services/knowledge/` montado por la API; página `/knowledge` en el backoffice; `scripts/evaluate_rag_retrieval.py`; `data/eval/test-queries.json` y resultados en `data/eval/rag/`; diseño en `docs/rag/rag-design.md`.
- Infra y dependencias: servicio `qdrant` (`qdrant/qdrant:v1.20.3`) en Compose con volumen; `qdrant-client==1.20.1` y `openai==3.69.0` añadidos con `uv add` (uv 0.6.17, el de la imagen) en `data/pipelines` y `services/api`, sin cambiar versiones existentes. Variables `GEEKS_LLM_*`, `RAG_*` y `QDRANT_*` en `.env.example`, sin valores secretos.
- Modelos del gateway de 4Geeks (`GET /v1/models`): embeddings `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` (único de embeddings, 1024 dimensiones) y generación `madrid-spain/openrouter/deepseek/deepseek-v4-flash`. `min_score = 0.35`, elegido entre la mejor similitud de las preguntas fuera de alcance (0,29) y la peor del chunk correcto (0,43).
- Verificado: 14 chunks (3/5/3/3); Recall@3 14/14 con y sin umbral; 0/19 respuestas con cifras fuera del contexto (tras prohibir en el prompt calcular cifras nuevas: el modelo aplicaba el 150 % de larga duración); `tests/pipelines/test_rag.py` 28 passed (fallos introducidos en el filtro y en `query()` los detectan); API 224 passed y 34 skipped; backoffice 21 tests, typecheck y build; endpoint real por Compose (200 con respuesta generada, 503 sin clave, 422); UI con Playwright sobre `next build` en claro, oscuro, error 503 y móvil sin desbordamiento.
- La clave local del gateway está en el `.env` del usuario con nombres propios (`embedings_2`, `url_embedings`, `model_embedings`, `model`); para las ejecuciones se mapearon a `GEEKS_LLM_API_KEY` y `RAG_*` en el entorno del comando, sin tocar el `.env`.
- Pendiente: logging INFO de la API (no se ven `rag_retrieve` ni `trackflow.http` en Compose), autenticación del endpoint, corpus en inglés y la ambigüedad del documento de tarifas («150% sobre la tarifa estándar»).

## Agente LangGraph, Parte 1 (2026-12-14)

- Enunciado «Agente de Soporte con LangGraph — Parte 1 de 2: Migración y Flujo del Agente» (`ai-eng-langgraph-agent-base`) pegado en la sesión, igual al del syllabus; solución de referencia leída. Rama `feature/langgraph-agent-base` desde `feature/rag-knowledge-base` (PR #18 sin mergear todavía).
- Código: `services/agent/` (estado, nodos, grafo, trace, router y README); `POST /agent/query` y `GET /agent/traces/{trace_id}` montados en la API; `scripts/export_agent_traces.py`; casos y traces reales en `data/eval/agent/`; evals en `tests/pipelines/test_agent_evals.py`; tests HTTP en `services/api/tests/test_agent.py`.
- Decisiones: estado sin historial (cada pregunta es una corrida con su `thread_id`). Sin contexto por encima del umbral se responde con una frase fija, sin llamar al modelo. Una pregunta vacía o de menos de 3 caracteres termina en `receive_question` (422). Los errores de nodo pasan al estado y la API responde 503/500 sin detalles internos.
- Verificado:
  - `tests/pipelines`: 126 passed y 9 skipped (43 evals nuevos);
  - API: 238 passed y 34 skipped;
  - ruff limpio;
  - los evals detectan los fallos introducidos a propósito (sin rama de contexto vacío, nodo con `query()`, pregunta vacía hacia `retrieve`);
  - Compose real: 200 con respuesta y trace, 422, 404 y 503 con Qdrant parado.
- Pendiente: checkpointer durable (SQLite/Postgres) antes de producción; Parte 2 (tools fuera del RAG).
