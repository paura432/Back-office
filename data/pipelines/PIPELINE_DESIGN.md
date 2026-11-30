# Pipeline de desempeño de negocio — Diseño (Parte 1 de 3)

> **Versión 2, rehecha sobre el BRIEFING.** La primera versión de este diseño se hizo sin el BRIEFING de data pipelines y tomó de `CONTEXT.md` otro entregable (informe ejecutivo diario por país en `reporting.executive_kpis_daily`). Esta versión parte del BRIEFING de TrackFlow (`content/contexts/06-telemetry-data-pipelines/data-pipelines/trackflow-BRIEFING.es.md` del syllabus de 4Geeks) y de las métricas obligatorias de su BRIEFING de telemetría (`.../telemetry/trackflow-BRIEFING.es.md`). La arquitectura se mantiene: Prefect, esquema `reporting`, carga idempotente con upsert, huella para eventos tardíos, log de corridas y endpoints en `services/reporting/`. Cambian el entregable, los KPIs, los eventos fuente, el grano, la tabla de destino y los endpoints.
>
> **Estado:** implementado (Partes 2 y 3) en `data/pipelines/pipeline.py`, la migración `20261130140000_create_weekly_warehouse_client_performance.sql`, `services/reporting/` y el dashboard `/reporting` del backoffice. La §9 resume cómo se ejecuta, con qué frecuencia, los subflows, los tests y el dashboard.

| Dato | Valor del BRIEFING |
|---|---|
| Entregable | «Reporte Semanal de Desempeño por Almacén y Cliente»: consolidado semanal, por almacén y por cliente, de throughput, actividad de quiebre de stock y precisión de inventario |
| Audiencia | Thomas (CEO) y Ana (Head of Warehouse Operations). Miguel usa la frecuencia de quiebre para avisar a los clientes |
| Frecuencia | Semanal, fresco el lunes por la mañana |
| KPIs | Volumen de entrada, throughput de salida, frecuencia de quiebre de stock y tasa de discrepancia |
| Eventos fuente | `inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered`, `inventory_discrepancy_detected` |
| Grano | Una fila por `warehouse` × `client_id` × semana ISO (`week_start` = lunes, UTC) |
| Tabla de destino | `reporting.weekly_warehouse_client_performance` |
| Endpoints | `GET /reporting/weekly-warehouse-client-performance`, `GET /reporting/pipeline-runs/latest`, `POST /reporting/pipeline-runs`, en `services/reporting/` |

---

## 1. Estado actual

### 1.1 Qué telemetría capturamos

El contrato [`docs/telemetry/event-schemas.json`](../../docs/telemetry/event-schemas.json) define 39 tipos de evento con un sobre común de 8 campos (`eventId`, `timestamp`, `sessionId`, `userId`, `event_type`, `schemaVersion` = `1.0.0`, `requestId`, `properties`) y una allowlist cerrada de propiedades por evento.

Hoy solo se emiten cuatro:

| Evento | Origen | Cuándo llega |
|---|---|---|
| `page_viewed`, `web_vitals_measured`, `frontend_error_occurred` | Backoffice (`uis/backoffice/src/services/telemetry.ts`) | Lotes cada 30 s o cada 20 eventos, 3 reintentos con los mismos `eventId` y `sendBeacon` al ocultar la página. Cola en memoria, sin buffer persistente |
| `inventory_movement_recorded` | Backend, `POST /inventory/movements` (solo demo local) | En una `BackgroundTask` tras confirmar el movimiento. Si el almacén de telemetría falla se descarta sin reintento |

**Ninguno de los cuatro eventos del BRIEFING se emite todavía**, y tres ni siquiera están en el contrato. El plan de telemetría se diseñó sin el BRIEFING de telemetría y tiene eventos parecidos, pero con otros nombres y otras propiedades:

| Evento del BRIEFING | En el contrato actual | Diferencia |
|---|---|---|
| `inbound_order_created` | No existe. Lo más cercano es `inventory_movement_recorded` con `quantity_delta` > 0 | Un movimiento positivo no es una orden de entrada (también puede ser un ajuste) y no lleva `client_id` |
| `outbound_order_created` | No existe. `order_created` es el alta del pedido, no el despacho | Otro hecho y sin `warehouse` |
| `stock_threshold_triggered` | `inventory_stock_low_detected` (demo local, sin emitir) | Otro nombre; lleva `sku`, `warehouse`, `current_quantity` y `threshold`, sin `client_id` |
| `inventory_discrepancy_detected` | Existe (futuro, `batch` desde un job) | Lleva `sku`, `warehouse`, `system_quantity`, `counted_quantity` y `source_system`; le faltan `client_id`, `product_category` y `quantity` |

Además, el contrato codifica el almacén como `los-angeles` y el BRIEFING como `los_angeles`, y la demo de inventario no tiene el concepto de cliente: ningún modelo de `services/api` guarda `client_id`. El pipeline no sustituye los eventos del BRIEFING por los parecidos (el BRIEFING lo pide así para la v1); alinear el contrato y emitir los cuatro eventos es trabajo de telemetría (§8).

### 1.2 Dónde se almacena

`public.telemetry_events` en Supabase (Postgres 17), solo en local. Migraciones en `services/api/supabase/migrations/`; detalle en [`docs/telemetry/storage.md`](../../docs/telemetry/storage.md).

- Columnas: `event_id` (uuid, PK), `event_type`, `timestamp` (timestamptz, hora del hecho en origen), `service`, `session_id`, `user_id`, `request_id` y `tags` (jsonb con las `properties` del evento más `schemaVersion`).
- Inmutable: los triggers bloquean UPDATE, DELETE y TRUNCATE. La ingesta usa `insert … on conflict do nothing`, así que un `eventId` repetido no se guarda dos veces.
- Acceso: RLS forzado y sin permisos para `anon`, `authenticated` ni `service_role`. La API escribe con `telemetry_writer` (solo INSERT) y lee con `telemetry_reader` (solo SELECT).
- Índices sobre `timestamp`, `event_type` y GIN sobre `tags`.
- **No hay columna de hora de ingesta.** Solo sabemos cuándo ocurrió el hecho, no cuándo llegó. El diseño de eventos tardíos (§2.5) parte de esta limitación.

### 1.3 Qué responde el reporte técnico

`GET /telemetry/report` calcula al vuelo, con pandas, cuatro métricas para el equipo de ingeniería ([`docs/telemetry/report.md`](../../docs/telemetry/report.md)). El código está en `services/api/app/telemetry/analysis.py`: el enunciado habla de `services/telemetry/analysis.py`, pero en este monorepo vive dentro de la API porque el contenedor solo monta `services/api`.

| Métrica | Pregunta técnica |
|---|---|
| `events_per_day` | ¿Cuántos eventos registra cada servicio al día y de qué tipo? |
| `error_rate_per_day` | ¿Qué proporción de sesiones del navegador sufre algún error de frontend? |
| `frontend_errors_per_day` | ¿Dónde y cómo falla el frontend? |
| `web_vitals_per_day` | ¿Cómo de rápido cargan las páginas para usuarios reales (TTFB, FCP, LCP, INP, CLS)? |

No guarda nada: cada petición recalcula sobre un periodo de hasta 90 días con una caché de 60 s en memoria.

### 1.4 La brecha

| Pregunta de negocio | Quién la hace | ¿La responde el reporte técnico? |
|---|---|---|
| ¿Cuántas unidades de cada cliente recibió cada almacén esta semana? | Ana, para planificar capacidad | No |
| ¿Cuántos pedidos de cada cliente preparó y despachó cada almacén? | Ana y Thomas | No |
| ¿Cuántas veces se quedó un SKU de un cliente por debajo del mínimo? | Miguel, para avisar al cliente | No |
| ¿Qué combinaciones almacén/cliente necesitan una auditoría de inventario? | Ana | No |
| ¿Ha cambiado alguna cifra del reporte ya publicado? | Thomas | No: no persiste resultados ni guarda versiones |

El reporte técnico mide la salud del software, no la de la operación. Hoy los directores arman este consolidado a mano cada domingo por la noche. Hace falta un pipeline propio que se ejecute con un calendario fijo, persista los cuatro KPIs con vocabulario de negocio en un esquema separado y deje rastro de auditoría de cada cifra.

---

## 2. Diseño del pipeline

### 2.1 Propósito

**Calcular cada lunes, a partir de `public.telemetry_events`, la tabla `reporting.weekly_warehouse_client_performance` que alimenta el «Reporte Semanal de Desempeño por Almacén y Cliente» de Thomas y Ana, con el volumen de entrada, el throughput de salida, la frecuencia de quiebre de stock y la tasa de discrepancia de cada almacén y cliente, construidos sobre los eventos obligatorios `inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered` e `inventory_discrepancy_detected`.**

### 2.2 KPIs de la v1

| KPI | Columna | Cálculo por almacén, cliente y semana | Evento fuente | Clave de deduplicación |
|---|---|---|---|---|
| Volumen de entrada | `inbound_units_count` | Σ `quantity` | `inbound_order_created` | `(order_id, product_id)` si llega `order_id`; si no, `event_id` |
| Throughput de salida | `outbound_orders_count` | nº de pedidos distintos | `outbound_order_created` | `order_id` si llega; si no, `event_id` |
| Frecuencia de quiebre de stock | `stockout_events_count` | nº de eventos | `stock_threshold_triggered` | `(warehouse, client_id, product_id, timestamp)` |
| (apoyo) | `discrepancy_events_count` | nº de eventos | `inventory_discrepancy_detected` | `(warehouse, client_id, product_id, timestamp)` |
| Tasa de discrepancia | `discrepancy_rate` | `discrepancy_events_count / outbound_orders_count`; 0 si no hubo pedidos | las dos anteriores | — |

Reglas de cálculo:

- **Semana:** `week_start` es el lunes de la semana ISO del `timestamp` del evento en UTC (`pd.to_datetime(..., utc=True).dt.to_period("W-SUN").dt.start_time`). Es la hora del hecho, no la de llegada.
- **Almacén y cliente:** salen de `properties.warehouse` y `properties.client_id`. Cada fila pertenece a un único cliente; nunca sumamos clientes. Un evento sin `warehouse` o `client_id` válidos no entra en ningún KPI y se cuenta en `events_invalid`.
- **Códigos de almacén:** la tabla guarda los del BRIEFING (`los_angeles`, `zaragoza`). Mientras el contrato siga con `los-angeles`, la transformación acepta las dos grafías y guarda la del BRIEFING (§8).
- **Pedidos distintos:** el BRIEFING define el throughput como «conteo de `outbound_order_created`» y fija para los eventos de inventario `product_id` y `quantity`, lo que sugiere un evento por línea de pedido. Si un pedido con tres SKU genera tres eventos, contarlos daría tres pedidos. Por eso proponemos `order_id` como campo aditivo (§7) y contar pedidos distintos; si no llega, cada evento cuenta como un pedido, que es la definición literal.
- **Tasa de discrepancia:** es una razón de recuentos de la misma semana, no la proporción de pedidos concretos con discrepancia: el evento de discrepancia sale de un conteo físico y no se puede enlazar con un pedido. Puede superar 1. El 0 sin pedidos lo fija el BRIEFING; el dashboard debe mostrarlo como «sin pedidos» cuando `outbound_orders_count = 0`, no como precisión perfecta.
- **Quiebres:** cada `stock_threshold_triggered` es un cruce del mínimo, así que se cuentan eventos, no SKUs distintos. Un SKU que cae dos veces en la semana cuenta dos.

Fuera de la v1: `direct_stock_edit_rejected` (métrica obligatoria de telemetría, pero el BRIEFING del pipeline no la usa), el desglose por SKU o categoría, la comparación entre países y cualquier coste. El BRIEFING dice que no hay dimensión de moneda en este entregable.

### 2.3 Formato de extracción

| Aspecto | Detalle |
|---|---|
| Fuente | `public.telemetry_events` (Supabase Postgres 17), solo lectura con un rol miembro de `telemetry_reader`. Ninguna otra tabla en la v1 |
| Forma de cada fila | `event_id` uuid, `event_type` text, `timestamp` timestamptz, `service` text, `tags` jsonb. Las dimensiones están en `tags`: `warehouse`, `client_id`, `product_id`, `product_category`, `quantity` (mínimos del BRIEFING) y `order_id` (aditivo, §7) |
| Tipos | `timestamp` a UTC; `quantity` entero ≥ 1 en las entradas; `warehouse` en la lista de almacenes; `client_id` y `product_id` texto no vacío. Una fila que no cumple se descarta y se cuenta en `events_invalid` |
| Cómo llegan los datos | Append-only y continuo, en `stream` desde el backend (órdenes y umbrales) y en `batch` desde el job de conciliación (discrepancias). Nunca se actualiza una fila existente |
| Lectura del pipeline | Por ventana de semanas, filtrando por `event_type = any(...)` y por `"timestamp"` (índices btree). Incluye los 7 días anteriores a la ventana para deduplicar pedidos reenviados. Nunca lee la tabla entera |

Consultas de extracción (esbozo):

```sql
-- Eventos de los cuatro tipos en la ventana, con 7 días previos para deduplicar
select event_id, event_type, "timestamp", service, tags
from public.telemetry_events
where event_type = any(%(source_types)s)
  and "timestamp" >= %(window_start)s - interval '7 days'
  and "timestamp" <  %(window_end)s;

-- Latido por almacén y día: distingue "cero actividad" de "no ha llegado nada"
select tags->>'warehouse' as warehouse, ("timestamp" at time zone 'UTC')::date as day, count(*) as events
from public.telemetry_events
where service = 'backend' and tags ? 'warehouse'
  and "timestamp" >= %(window_start)s and "timestamp" < %(window_end)s
group by 1, 2;

-- Huella de cada semana: detecta semanas ya publicadas que han cambiado
select date_trunc('week', "timestamp" at time zone 'UTC')::date as week_start,
       count(*) as events,
       md5(string_agg(event_id::text, ',' order by event_id)) as checksum
from public.telemetry_events
where event_type = any(%(source_types)s)
  and "timestamp" >= %(audit_start)s and "timestamp" < %(window_end)s
group by 1;
```

`date_trunc('week', …)` en Postgres devuelve el lunes, igual que la semana ISO de pandas.

### 2.4 Flujo de datos

```mermaid
flowchart LR
  TE[("public.telemetry_events<br/>inbound_order_created · outbound_order_created<br/>stock_threshold_triggered · inventory_discrepancy_detected")]

  subgraph EX["1 · Extracción: extract_weekly_performance_events"]
    E1["SQL por event_type y ventana de semanas<br/>+ 7 días para dedupe<br/>+ latido por almacén y día"]
  end

  subgraph TR["2 · Transformación: compute_weekly_performance (+ check_weekly_performance_quality)"]
    T1["timestamp → week_start (lunes UTC)<br/>validar warehouse y client_id"] --> T2["Dedupe por clave natural<br/>order_id · producto + timestamp"]
    T2 --> T3["Agregar por warehouse × client_id × week_start<br/>4 recuentos + discrepancy_rate"]
    T3 --> T4["Cobertura por semana y almacén<br/>+ source_checksum"]
  end

  subgraph LO["3 · Carga: load_weekly_warehouse_client_performance"]
    L1["Una semana = una transacción:<br/>upsert por (warehouse, client_id, week_start)<br/>+ borrado de obsoletos"]
  end

  TE --> E1 --> T1
  T4 --> L1
  L1 --> K[("reporting.weekly_warehouse_client_performance")]
  L1 -. trigger .-> H[("reporting.weekly_warehouse_client_performance_history")]
  L1 --> R[("reporting.pipeline_runs<br/>reporting.pipeline_run_weeks")]
  K --> S1["services/reporting<br/>GET /reporting/weekly-warehouse-client-performance"] --> D["Reporte semanal<br/>uis/backoffice"]
  R --> S2["services/reporting<br/>GET /reporting/pipeline-runs/latest"]
  TE -. lectura independiente, sin cambios .-> TT["GET /telemetry/report<br/>analysis.py"]
```

### 2.5 Actualizaciones de registros existentes

`telemetry_events` es append-only, así que la fuente nunca modifica una fila. Las «actualizaciones» llegan de tres formas:

1. **El mismo hecho, enviado otra vez con otro `eventId`** (un reintento del backend que genera un UUID nuevo, el job de conciliación que vuelve a procesar un conteo). En la transformación se deduplica por la clave natural de §2.2 y se queda la primera aparición por `timestamp` y, en caso de empate, por `event_id`. Para los umbrales y las discrepancias la clave incluye el `timestamp` del hecho, que un reenvío conserva. La lectura incluye 7 días previos a la ventana para que un pedido reenviado no cuente en dos semanas.
2. **Un evento tardío de una semana ya calculada.** Como no hay hora de ingesta, cada corrida calcula la huella de las últimas 5 semanas cerradas (`count` y `md5` de los `event_id` fuente, consulta de §2.3) y la compara con la guardada en `pipeline_run_weeks` la última vez que se cargó esa semana. Se recalcula desde la primera semana con cambios hasta la última semana cerrada.
3. **Una fila de destino que cambia.** La carga es un upsert sobre el `unique (warehouse, client_id, week_start)` del BRIEFING. Solo actualiza cuando cambia algún recuento (`where … is distinct from …`) y un trigger copia la versión anterior a `reporting.weekly_warehouse_client_performance_history`. Las combinaciones de esa semana que ya no aparecen se borran en la misma transacción, y el trigger también guarda lo borrado.

```sql
insert into reporting.weekly_warehouse_client_performance as t
       (warehouse, client_id, week_start, inbound_units_count, outbound_orders_count,
        stockout_events_count, discrepancy_events_count, discrepancy_rate, computed_at)
select … from jsonb_to_recordset(%(rows)s::jsonb) as r(…)
on conflict (warehouse, client_id, week_start) do update
set inbound_units_count = excluded.inbound_units_count,
    outbound_orders_count = excluded.outbound_orders_count,
    stockout_events_count = excluded.stockout_events_count,
    discrepancy_events_count = excluded.discrepancy_events_count,
    discrepancy_rate = excluded.discrepancy_rate,
    computed_at = excluded.computed_at
where (t.inbound_units_count, t.outbound_orders_count, t.stockout_events_count, t.discrepancy_events_count)
      is distinct from
      (excluded.inbound_units_count, excluded.outbound_orders_count, excluded.stockout_events_count, excluded.discrepancy_events_count);
```

Una cifra del reporte del lunes puede cambiar si llega un evento tardío, pero nunca se suma dos veces y la versión publicada queda en el histórico con el `run_id` que la sustituyó.

### 2.6 Tabla de destino y endpoints

Todo vive en el esquema `reporting`, que **no se expone en la Data API** (`[api].schemas` en `services/api/supabase/config.toml` sigue siendo `public`, `graphql_public`). El pipeline nunca escribe en `telemetry_events`.

**`reporting.weekly_warehouse_client_performance`**, exactamente como la define el BRIEFING:

```sql
create table reporting.weekly_warehouse_client_performance (
  id uuid primary key default gen_random_uuid(),
  warehouse text not null,
  client_id text not null,
  week_start date not null,
  inbound_units_count integer not null default 0,
  outbound_orders_count integer not null default 0,
  stockout_events_count integer not null default 0,
  discrepancy_events_count integer not null default 0,
  discrepancy_rate numeric not null default 0,
  computed_at timestamptz not null default now(),
  unique (warehouse, client_id, week_start)
);
```

Una combinación almacén/cliente tiene fila en una semana si tuvo al menos un evento de los cuatro tipos. Que falte una fila no dice por sí solo si no hubo actividad o si no llegaron datos: eso lo dice la cobertura de `pipeline_run_weeks` (§6.4). No añadimos columnas de auditoría a esta tabla para no apartarnos del esquema del BRIEFING; la trazabilidad va en las tablas de apoyo.

| Tabla de apoyo | Para qué |
|---|---|
| `reporting.weekly_warehouse_client_performance_history` | Versiones anteriores (`old.*`, operación, `run_id` que la sustituyó y `changed_at`). Append-only con los mismos triggers que `telemetry_events` |
| `reporting.pipeline_runs` | Log de ejecución, una fila por corrida (§3.2) |
| `reporting.pipeline_run_weeks` | Checkpoint, huella, cobertura y calidad por corrida y semana (§3.3) |

Permisos, con el mismo patrón que la telemetría: RLS forzado; `reporting_writer` (rol del pipeline: SELECT, INSERT, UPDATE y DELETE en `reporting.*`, sin acceso a `telemetry_events`) y `reporting_reader` (rol de los endpoints: solo SELECT). El rol de login del pipeline pertenece a `telemetry_reader` y a `reporting_writer`. La migración va en `services/api/supabase/migrations/`, porque es la misma base de datos.

Endpoints del BRIEFING en `services/reporting/` (detalle en §5), separados de `services/telemetry/` y de `GET /telemetry/report`:

| Endpoint | Uso |
|---|---|
| `GET /reporting/weekly-warehouse-client-performance` | Consulta de los KPIs de una semana: el feed del reporte |
| `GET /reporting/pipeline-runs/latest` | Estado y metadata de la última corrida |
| `POST /reporting/pipeline-runs` | Disparo manual |

---

## 3. Resiliencia e idempotencia

### 3.1 Estrategia de idempotencia

El resultado de cada semana es una función determinista de los eventos guardados con ese `week_start` (y de los 7 días previos para deduplicar pedidos). La carga reemplaza la semana completa, nunca suma sobre lo que había:

- **Unidad atómica = una semana.** Cada `week_start` se carga en una transacción: upsert de sus filas, borrado de combinaciones obsoletas y escritura de su fila en `pipeline_run_weeks`. O entra la semana entera o no entra nada de ella.
- **Upsert sobre el `unique` del BRIEFING con guarda de cambio.** Reescribir una semana con los mismos datos no modifica ninguna fila ni genera histórico.
- **Sin `INSERT` ciego.** El constraint impide duplicar filas y el upsert lo resuelve.

**Qué pasa si la carga falla y se vuelve a ejecutar.** Corrida A con las semanas del 2, 9 y 16 de noviembre:

1. Se confirma la semana del 2. Durante la del 9 se cae la conexión: su transacción hace rollback y la del 16 no llega a empezar.
2. `load_weeks` agota sus reintentos, la corrida A termina en `Failed` y `pipeline_runs` guarda `status = failed`, `failed_stage = load` y `last_completed_week = 2026-11-02`.
3. La corrida B (reintento manual o siguiente cron) usa la misma ventana. La semana del 2 se recalcula con los mismos eventos y da las mismas cifras: el upsert no cambia nada (`rows_unchanged`). Las del 9 y el 16 se insertan.
4. Estado final: idéntico al de una corrida limpia, haga falta uno o varios reintentos.

No puede quedar una semana a medias, porque upsert y borrado van en la misma transacción, ni con cifras infladas, porque nunca se suma sobre lo existente.

### 3.2 Log de ejecución: `reporting.pipeline_runs`

| Campo | Tipo | Por qué es necesario para auditar |
|---|---|---|
| `run_id` | `uuid` PK | Es el id del flow run de Prefect. Une el registro con los logs de Prefect, con sus semanas en `pipeline_run_weeks` y con el histórico |
| `flow_name` | `text` not null | Qué flow escribió |
| `trigger` | `text` not null, check (`schedule`, `manual`) | Quién la lanzó. Imprescindible para investigar solapamientos entre el cron y un disparo manual |
| `requested_by` | `text` null | Seudónimo `usr_…` en disparos manuales (null mientras no haya Auth) |
| `window_start`, `window_end` | `date` not null | Primer y último `week_start` recalculados. Sin esto no sabemos qué cubrió cada corrida |
| `started_at` | `timestamptz` not null | Inicio. Con `finished_at` da la duración y detecta corridas colgadas |
| `finished_at` | `timestamptz` null | Fin. Null con `status = running` durante horas = corrida huérfana |
| `status` | `text` not null, check (`running`, `completed`, `failed`, `crashed`, `cancelled`, `skipped`) | Estado final, alineado con Prefect (§4.3) |
| `failed_stage` | `text` null (`extract`, `transform`, `quality`, `load`) | Dónde falló, para saber desde dónde retomar |
| `last_completed_week` | `date` null | Última semana confirmada en carga |
| `events_extracted` | `integer` | Eventos leídos de la fuente |
| `events_deduplicated` | `integer` | Duplicados de negocio descartados. Si sube, estamos duplicando mediciones |
| `events_invalid` | `integer` | Eventos sin `warehouse`, `client_id` o `quantity` válidos. Si sube, algún productor ha cambiado |
| `rows_inserted`, `rows_updated`, `rows_unchanged`, `rows_deleted` | `integer` | Conciliación de la carga. Un reintento sobre datos ya cargados debe dar todo `unchanged` |
| `late_weeks_detected` | `integer` | Semanas con huella cambiada antes de la última semana cerrada |
| `source_max_timestamp` | `timestamptz` null | Evento más reciente leído: frescura real del dato |
| `pipeline_version` | `text` not null | Versión del código que produjo las cifras |
| `error_class`, `error_message` | `text` null | Clase de la excepción y mensaje saneado, nunca DSN ni credenciales |

### 3.3 Checkpoint por semana: `reporting.pipeline_run_weeks`

PK `(run_id, week_start)`. Columnas: `status` (`loaded`, `failed`), `events_extracted`, `events_after_dedupe`, `rows_written`, `source_checksum` (la huella que compara §2.5), `coverage` (jsonb con el estado de §6.4 por almacén y tipo de evento), `quality` (jsonb con el latido por almacén y día, duplicados, inválidos y timestamps en el futuro) y `finished_at`.

Se escribe en la misma transacción que la carga de la semana: si existe la fila `loaded`, las cifras de esa semana están confirmadas. Sirve para saber hasta dónde llegó una corrida fallida y para comparar semanas entre corridas. Recalcular una semana ya cargada es barato y no cambia nada, así que el reintento procesa la ventana completa en vez de «saltar semanas», que es más fácil de equivocar.

---

## 4. Mapeo a Prefect

### 4.1 Flow principal y subflows

`business_performance_flow(window_start: date | None, window_end: date | None, trigger: str = "schedule")`. Sin ventana, recalcula la última semana cerrada más las semanas tardías detectadas. Registra la corrida, toma el candado, llama a las etapas y cierra el log. Cada etapa es un subflow con entradas y salidas explícitas, como en la Parte 3:

| Subflow | Etapa | Tasks |
|---|---|---|
| `extract_weekly_performance_events` | Extracción | `detect_changed_weeks`, `extract_events` |
| `compute_weekly_performance` | Transformación | `prepare_events`, `compute_inbound_units`, `compute_outbound_orders`, `compute_stockout_events`, `compute_discrepancies`, `build_weekly_rows`, `assign_coverage` |
| `check_weekly_performance_quality` (no crítico) | Calidad | `check_quality` |
| `load_weekly_warehouse_client_performance` | Carga | `load_weeks` |

### 4.2 Tasks

| Task | Etapa | Reintentos | Notas |
|---|---|---|---|
| `register_run` | Control | 3 | Inserta la fila `running`, marca como `crashed` las huérfanas y toma el candado (§6.10) |
| `detect_changed_weeks` | Extracción | 3 (10 s, 60 s, 300 s) | Huella de 5 semanas contra `pipeline_run_weeks` y ventana final |
| `extract_events` | Extracción | 3 (10 s, 60 s, 300 s) | Lectura de §2.3; devuelve un DataFrame |
| `prepare_events` | Transformación | 0 | Función pura: UTC → `week_start`, validación, normalización del almacén y dedupe. Caché de 1 h por contenido |
| `compute_inbound_units`, `compute_outbound_orders`, `compute_stockout_events`, `compute_discrepancies` | Transformación | 0 | Una por KPI. Un reintento no arreglaría un error determinista |
| `build_weekly_rows` | Transformación | 0 | Une los cuatro recuentos en una fila por almacén, cliente y semana y calcula `discrepancy_rate` |
| `assign_coverage` | Transformación | 0 | Estado por semana, almacén y tipo de evento (§6.4) |
| `check_quality` | Calidad | 0 | Latido, duplicados, inválidos, fechas futuras y comparación con la mediana de 4 semanas |
| `load_weeks` | Carga | 3 (10 s, 60 s, 300 s) | Una semana por transacción (§3.1) |
| `finish_run` | Control | 3 | Cierra `pipeline_runs` con contadores y estado |

Las tasks con acceso a la base de datos solo reintentan errores transitorios (`retry_condition_fn` con `psycopg.OperationalError`) y no usan caché: una reejecución tiene que releer la fuente por si han llegado eventos tardíos.

### 4.3 Estados relevantes

| Estado de Prefect | Qué significa aquí | `pipeline_runs.status` |
|---|---|---|
| `Scheduled` / `Late` | El cron la ha programado / no ha arrancado a su hora: el lunes no habrá reporte fresco | (aún no hay fila) |
| `Pending` / `AwaitingConcurrencySlot` | Esperando al worker o a que termine otra corrida | (aún no hay fila) |
| `Running` | En ejecución | `running` |
| `AwaitingRetry` / `Retrying` | Una task reintenta un error transitorio | `running` |
| `Completed` | Todas las semanas cargadas | `completed` |
| `Failed` | Una task agotó sus reintentos (`on_failure` registra etapa y error) | `failed` |
| `Crashed` | El proceso murió (`on_crashed`; si ni eso se ejecuta, lo detecta la siguiente corrida) | `crashed` |
| `Cancelled` | Cancelada a mano o porque otra corrida tenía el candado | `cancelled` / `skipped` |

### 4.4 Blocks y configuración

| Block | Tipo | Contenido |
|---|---|---|
| `business-performance-source-dsn` | `Secret` | DSN de Supabase con el rol de login del pipeline (miembro de `telemetry_reader`) |
| `business-performance-reporting-dsn` | `Secret` | DSN para escribir en `reporting` (miembro de `reporting_writer`). Va separado para poder leer de una réplica sin tocar el código |
| `business-performance-alerts` | Bloque de notificación | Aviso en `Failed`, `Crashed` y `Late` mediante una Automation. Canal por decidir: `CONTEXT.md` solo cuenta que hoy los fallos se conocen por WhatsApp |

Lo que no es secreto va en el código, versionado con `pipeline_version`: la auditoría de 5 semanas, los 7 días de dedupe, la lista de almacenes y la tabla de equivalencias de códigos. El calendario va en el deployment `business-performance-weekly`: cron `0 4 * * 1` en UTC, con `concurrency_limit=1` y cola. El lunes a las 04:00 UTC la semana UTC lleva 4 horas cerrada; son las 05:00 en Zaragoza y el domingo por la noche en Los Ángeles, así que el reporte está fresco el lunes por la mañana en los dos almacenes.

---

## 5. Integración con la aplicación (solo diseño)

### 5.1 Dónde vive cada pieza

```text
data/pipelines/
  pipeline.py           business_performance_flow, sus subflows y tasks, y la línea de comandos
  business_performance/
    config.py           parámetros no secretos
    storage.py          SQL de la fuente y del destino
    entrypoints.py      get_weekly_performance, get_latest_run, trigger_run  ← lo único que importa services/
data/process/
  weekly_performance.py funciones pandas puras: prepare_events, una por KPI, assign_coverage, plan_window
services/reporting/     router y modelos Pydantic de los endpoints, sin lógica de ETL
tests/pipelines/        tests unitarios y de integración del pipeline
```

`services/reporting/` importa de `data/pipelines/`; nunca al revés. Ninguna regla de cálculo, SQL de extracción ni upsert vive en `services/`. El código llega al contenedor de la API como ya se resolvió en la Parte 2: Compose monta `./services/reporting` y `./data` en solo lectura bajo `/repo` con `PYTHONPATH=/repo`. El worker de Prefect corre aparte; la API solo dispara y lee.

### 5.2 Endpoints

| Endpoint | Función de `data/pipelines/` | Respuesta |
|---|---|---|
| `GET /reporting/weekly-warehouse-client-performance?week_start=YYYY-MM-DD` | `entrypoints.get_weekly_performance(week_start)` | El JSON del BRIEFING: `week_start` y `entries` con `warehouse`, `client_id`, los cuatro recuentos y `discrepancy_rate`. Sin `week_start`, la semana calculada más reciente. 422 si la fecha no es lunes; 404 si esa semana no se ha calculado; 503 si la base de datos no responde. Solo lee `reporting.*` con `reporting_reader` |
| `GET /reporting/pipeline-runs/latest` | `entrypoints.get_latest_run()` | Última corrida y última completada: `run_id`, `trigger`, `status`, ventana, `started_at`, `finished_at`, contadores, `failed_stage` y error saneado; corrida activa si la hay; y la `coverage` de sus semanas, para que el reporte pueda decir «sin datos de Zaragoza» en vez de mostrar una tabla vacía. 404 si nunca ha corrido; 503 sin base de datos |
| `POST /reporting/pipeline-runs` | `entrypoints.trigger_run(window_start, window_end, requested_by)`, que llama a `run_deployment(..., timeout=0)` sobre `business-performance-weekly` | `202 {"run_id", "status": "scheduled"}`. 409 con el `run_id` activo si ya hay una corrida en marcha o esperando turno. 422 si las fechas no son lunes o la ventana supera 13 semanas. 503 si Prefect o la base de datos no responden |

El patrón de `pipeline-runs` vale para cualquier pipeline futuro, como pide el BRIEFING: si hay más de uno, se añade un `pipeline` como filtro sin cambiar la forma de la respuesta.

El disparo manual no puede ser público mientras no haya autenticación (las rutas de auth son stub 501): va detrás del mismo gate que el inventario demo (`APP_ENV` development/test).

---

## 6. Respuestas a las preguntas de diseño

### Idempotencia

**6.1 Duplicados en el origen.** Dos capas. En la ingesta, `eventId` es la PK de `telemetry_events` y `on conflict do nothing` descarta los reintentos del mismo evento. En la transformación, la clave natural de §2.2 elimina el mismo hecho enviado con otro `eventId`: `order_id` (más `product_id` en las entradas) para las órdenes, y almacén, cliente, producto y `timestamp` del hecho para umbrales y discrepancias. Sin `order_id`, una orden reenviada con otro `eventId` contaría dos veces; por eso proponemos el campo (§7).

**6.2 Reintento tras un fallo en la carga.** Ver §3.1: cada semana es una transacción y la carga reemplaza en lugar de sumar, así que la segunda corrida deja el mismo estado que una limpia.

**6.3 Eventos tardíos.** Ver §2.5: la huella de 5 semanas detecta las semanas que han cambiado, el upsert reemplaza la cifra y la versión publicada queda en el histórico con el `run_id` que la sustituyó. `computed_at` de la fila indica cuándo cambió por última vez, así que el reporte puede marcar las cifras revisadas después del lunes.

### Observabilidad

**6.4 Silencio frente a ausencia real.** `pipeline_run_weeks.coverage` guarda, por semana, almacén y tipo de evento, uno de estos estados:

| Estado | Condición | Cómo se muestra |
|---|---|---|
| `ok` | Hay eventos de ese tipo en ese almacén y semana | Las cifras |
| `no_activity` | 0 eventos de ese tipo, pero el backend sí envió otros eventos de ese almacén esa semana | 0 real |
| `capture_gap` | 0 eventos y el backend no envió nada de ese almacén esa semana: no se puede saber si hubo actividad | «Datos incompletos», nunca 0 |
| `not_instrumented` | El tipo de evento no ha aparecido nunca en `telemetry_events` antes del fin de la semana | «Sin medir todavía» |

Que el pipeline no se ejecutó es otra señal: no hay corrida reciente en `pipeline_runs` ni fila de esa semana en `pipeline_run_weeks`, Prefect marca la corrida programada como `Late` y `GET /reporting/pipeline-runs/latest` muestra un `finished_at` antiguo. Con los datos de hoy, los cuatro tipos saldrían `not_instrumented`.

Señales mínimas que registramos: `events_extracted`, `events_invalid`, `events_deduplicated`, `source_max_timestamp`, `late_weeks_detected` y el latido por almacén y día.

**6.5 Trazabilidad evento → informe.** Una cifra del reporte lleva a su fila de `weekly_warehouse_client_performance` (`warehouse`, `client_id`, `week_start`). Con `week_start`, `pipeline_run_weeks` da la corrida que la cargó, su `source_checksum` y su `events_after_dedupe`, y con eso se repite la consulta de extracción para ver exactamente qué `event_id` entraron. El `run_id` lleva a la corrida de Prefect. Para huecos y ráfagas, `quality` guarda el latido por almacén y día: un día a 0 en un almacén que normalmente emite es un hueco, y un pico muy por encima de lo habitual es una ráfaga. Para desfases, contamos eventos con `timestamp` en el futuro respecto a la corrida y semanas que reciben eventos después de calcularse (`late_weeks_detected`).

**6.6 Crecimiento o pérdida de datos.** Comparamos cada semana con la mediana de las 4 anteriores por almacén y lo leemos junto con señales que no deberían cambiar si el negocio solo crece:

- tasa de duplicados e inválidos: si sube con el volumen, estamos duplicando o un productor ha cambiado;
- coherencia operativa: un cliente con pedidos de salida y sin ninguna entrada durante semanas, o con más quiebres que pedidos, apunta a eventos perdidos;
- latido por almacén: si el volumen baja y el backend deja de emitir ciertos días, es pérdida de captura;
- conciliación con el sistema de registro cuando existan las tablas de órdenes. Hoy los eventos del backend se pierden sin reintento si falla el almacén de telemetría (`telemetry_emit_failed` en el log), y la conciliación es la única forma de medir esa pérdida.

### Recuperabilidad

**6.7 Caída de la base de datos.** Las tasks de extracción y carga reintentan 3 veces con espera creciente. Si la caída dura más, la corrida termina en `Failed`, y `last_completed_week` y `pipeline_run_weeks` indican hasta dónde llegó. La siguiente corrida recalcula la ventana completa: las semanas confirmadas no cambian y las demás se cargan (§3.1). El checkpoint persistido es la fila de `pipeline_run_weeks`, escrita en la misma transacción que las cifras de su semana.

**6.8 Buffer offline en el navegador.** Para estos KPIs no compensa. Los cuatro eventos los emite el backend al registrar una orden o un umbral, o el job de conciliación; ninguno nace en el navegador. Un buffer persistente en el navegador trae relojes desajustados, almacenamiento limitado, datos en dispositivos compartidos y versiones de esquema antiguas que llegan tarde. El riesgo de pérdida debe asumirlo la capa que conoce el hecho: el backend, con una tabla outbox en la misma transacción que la orden, en lugar de la `BackgroundTask` sin reintento actual.

**6.9 Reintentos sobre `POST /telemetry/events`.** Ya está así en la API y no cambia: el productor genera el `eventId` una vez y lo reutiliza en cada reintento, y la ingesta lo ignora si ya existe.

| Respuesta | Significado | ¿Reintentar? |
|---|---|---|
| `200 {"received", "stored", "rejected"}` | Guardado. `stored` menor que lo enviado sin `rejected` = duplicados ya almacenados | No |
| `422` | Lote mal formado; repetirlo no lo arregla | No |
| `503 {"detail": "Telemetry storage unavailable"}` | No se guardó nada del lote | Sí, con los mismos `eventId` y backoff |
| Error de red o timeout | Estado desconocido | Sí, con los mismos `eventId`: si ya se había guardado, devuelve `stored: 0` |

### Transversal

**6.10 Corridas concurrentes.** Cuatro capas:

1. **Una sola entrada.** El cron y el disparo manual lanzan el mismo deployment, con `concurrency_limit=1` y cola: la segunda corrida espera (`AwaitingConcurrencySlot`).
2. **Candado en la base de datos.** `register_run` abre una conexión de control para toda la corrida y pide `pg_try_advisory_lock` con la clave del pipeline. Si alguien ejecuta el flow fuera del deployment y no consigue el candado, termina `skipped`. Si el proceso muere, Postgres libera el candado al cerrar la conexión.
3. **La API no encola de más.** `POST /reporting/pipeline-runs` responde 409 con el `run_id` activo.
4. **Aunque coincidieran dos cargas**, el resultado sería el mismo: cada semana se recalcula entera y se escribe con upsert en su transacción, y las filas bloqueadas serializan las escrituras.

Señales de un solapamiento: más de una fila `running` en `pipeline_runs`, corridas `skipped` (con el `run_id` que tenía el candado en `error_message`) y corridas en `AwaitingConcurrencySlot`. `register_run` marca como `crashed` las filas `running` cuyo candado ya está libre.

---

## 7. Lo que no cambia y campos aditivos

- `services/api/app/telemetry/analysis.py` (el `services/telemetry/analysis.py` del enunciado), `GET /telemetry/report` y la página `/telemetry` del backoffice no se tocan.
- `public.telemetry_events` es solo fuente. El pipeline no escribe ahí, tampoco `report_weekly_generated`.
- Campo aditivo propuesto: `order_id` (texto, opcional) en `inbound_order_created` y `outbound_order_created`, cuando esos eventos existan en el contrato con los campos mínimos del BRIEFING. Permite deduplicar órdenes reenviadas y contar pedidos distintos aunque haya un evento por línea (§2.2). Es opcional, así que no rompe a ningún productor ni cambia el reporte técnico.

## 8. Decisiones abiertas y contradicciones

- **Los eventos del BRIEFING no existen en el contrato** (§1.1). Hay que añadir `inbound_order_created`, `outbound_order_created` y `stock_threshold_triggered`, ampliar `inventory_discrepancy_detected` con `client_id`, `product_category` y `quantity`, y emitirlos desde el backend. Es trabajo de telemetría, fuera de este hito, y cambia `event-schemas.json`. Hasta entonces, los cuatro KPIs salen `not_instrumented`. No sustituimos los eventos por `inventory_movement_recorded` ni `inventory_stock_low_detected`.
- **`inventory_stock_low_detected` frente a `stock_threshold_triggered`:** describen el mismo hecho con nombres distintos. Hay que decidir si se renombra o se añade el nuevo y se retira el antiguo; un renombrado no es un cambio aditivo.
- **Código de almacén:** `los-angeles` en el contrato y en la demo de inventario, `los_angeles` en el BRIEFING. La tabla usa el del BRIEFING y la transformación normaliza; lo correcto es alinear el contrato.
- **Cliente:** la demo de inventario no tiene clientes y no hay ninguna fuente de `client_id` en `services/api`. Hace falta en el modelo de producto antes de poder emitir los eventos.
- **Throughput por pedido o por línea** y **tasa de discrepancia como razón de recuentos:** ver §2.2. Seguimos las fórmulas del BRIEFING y lo indicamos en el reporte.
- **Zona horaria:** el BRIEFING fija semanas en UTC. El cron de las 04:00 UTC del lunes da un reporte fresco en los dos almacenes.
- **Retención:** el plan de telemetría propone conservar 90 días de eventos de negocio (hoy los triggers impiden borrarlos). El pipeline necesita al menos las 5 semanas de auditoría más 7 días.
- **Supabase remoto:** igual que la telemetría, solo existe el entorno local.

---

## 9. Implementación (Partes 2 y 3)

### 9.1 Ejecución y frecuencia

Desde la raíz del repositorio, con `BUSINESS_PERFORMANCE_SOURCE_DSN` (rol miembro de `telemetry_reader`) y `BUSINESS_PERFORMANCE_REPORTING_DSN` (rol miembro de `reporting_writer`), o con los bloques `Secret` de §4.4:

```sh
uv run --project data/pipelines python data/pipelines/pipeline.py                                    # última semana cerrada + semanas tardías
uv run --project data/pipelines python data/pipelines/pipeline.py --start 2026-11-02 --end 2026-11-30 # semanas que contienen el periodo
PREFECT_API_URL=http://127.0.0.1:4200/api uv run --project data/pipelines python data/pipelines/pipeline.py --serve
```

Con el entorno de `data/pipelines` activado vale `python data/pipelines/pipeline.py`. `--start` y `--end` aceptan cualquier día: se recalculan las semanas ISO completas que los contienen, así que `--start D --end D+1` recalcula la semana de `D` (lo usa el trabajo nocturno de telemetría).

**Frecuencia:** semanal, los lunes a las 04:00 UTC (deployment `business-performance-weekly`, `Cron("0 4 * * 1", timezone="UTC")`, `concurrency_limit=1` y cola). Guía completa (roles, variables, datos sintéticos y versiones) en [`README.es.md`](README.es.md).

### 9.2 Del diseño al código

| Diseño | Implementación |
|---|---|
| Tabla del BRIEFING, histórico y `pipeline_run_weeks` (§2.6, §3.3) | Migración `services/api/supabase/migrations/20261130140000_create_weekly_warehouse_client_performance.sql`. La tabla de destino es exactamente la del BRIEFING. La migración retira `executive_kpis_daily`, su histórico y `pipeline_run_days` de la versión provisional, y renombra en `pipeline_runs` las columnas de días a semanas (`last_completed_week`, `late_weeks_detected`) |
| Flow, cinco subflows y tasks (§4) | `data/pipelines/pipeline.py`. Entre subflows viajan los modelos Pydantic `PerformanceSourceEvents` y `WeeklyPerformance`; los DataFrames y las filas son campos excluidos de la serialización, así que en la UI de Prefect cada subflow muestra ventana y recuentos, no datos de negocio |
| KPIs (§2.2) | Funciones puras en `data/process/weekly_performance.py`, una por KPI, envueltas en una task cada una |
| Reintentos 3 (10 s, 60 s, 300 s) solo con `OperationalError` | `DB_TASK` en `pipeline.py`, con el motivo del número en un comentario |
| Paso no crítico con `return_state=True` | `check_weekly_performance_quality` (si falla, la carga sigue y cada semana guarda el motivo en `quality`) y `export_weekly_performance_snapshot` (resumen JSON en `data/eval/business_performance/runs/`) |
| Caché | `prepare_events`, con `cache_key_fn` (hash de los `event_id`, la ventana y el código de la transformación) y `cache_expiration` de 1 hora, explicados en un comentario |
| Idempotencia (§3.1) | `storage.load_week`: una semana por transacción, upsert sobre `unique (warehouse, client_id, week_start)` con guarda de cambio y borrado de obsoletos |
| Log de ejecución (§3.2) | `reporting.pipeline_runs`: inicio, fin, registros procesados, filas, estado, etapa y error saneado |
| Candado y corridas huérfanas (§6.10) | `register_run` con `pg_try_advisory_lock` en una conexión que dura toda la corrida |
| Endpoints (§5.2) | `services/reporting/router.py`, que importa de `data/pipelines/business_performance/entrypoints.py` |

### 9.3 Decisiones de implementación

- **Ventanas en semanas completas.** El flow siempre recalcula semanas ISO enteras. Una ventana explícita se amplía al lunes anterior y al lunes siguiente al último día, como mucho 13 semanas y hasta la semana en curso. La semana en curso se puede calcular (la recalcula el trabajo nocturno cada día) y el dashboard la marca «in progress».
- **Pedidos distintos.** Con `order_id` el throughput cuenta pedidos distintos; sin él, cada evento es un pedido, que es la definición literal del BRIEFING (§2.2).
- **Código de almacén.** La transformación acepta `los-angeles` (contrato actual) y guarda `los_angeles` (BRIEFING).
- **Cobertura por almacén.** El latido son los eventos de cualquier tipo que llevan `tags.warehouse`, por almacén y día. Sin él no se puede distinguir una semana sin actividad de una semana sin datos.
- **Endpoint semanal.** Sigue el contrato del BRIEFING sin campos añadidos. La cobertura de cada semana sale en `GET /reporting/pipeline-runs/latest`, junto con `records_processed`.
- **Endpoints anteriores retirados.** `GET /reporting/pipeline/status`, `GET /reporting/kpis` y `GET /reporting/pipeline/runs/{run_id}` desaparecen; los tres endpoints del BRIEFING los sustituyen.

### 9.4 Subflows, tests y dashboard (Parte 3)

Subflows: `extract_weekly_performance_events`, `compute_weekly_performance`, `check_weekly_performance_quality` (opcional), `load_weekly_warehouse_client_performance` y `export_weekly_performance_snapshot` (opcional). El flow principal registra la corrida, los llama en secuencia y decide qué hacer si algo falla. Cada uno se puede ejecutar por separado:

```python
from datetime import date, datetime, timezone
from data.pipelines import pipeline

source = pipeline.extract_weekly_performance_events(date(2026, 11, 30), date(2026, 11, 2), date(2026, 11, 30))
performance = pipeline.compute_weekly_performance(source)       # no toca la base de datos
quality = pipeline.check_weekly_performance_quality(source, performance, datetime.now(timezone.utc))
```

Tests en `tests/pipelines/`:

| Archivo | Qué prueba | Base de datos |
|---|---|---|
| `test_pipeline.py` | Las tasks de transformación (`task.fn`) con eventos en memoria de `inventory_events.py`: los cuatro KPIs calculados a mano con las definiciones del BRIEFING, pedidos reenviados (también entre semanas), un evento por línea sin `order_id`, entradas inválidas (cliente vacío, almacén desconocido, cantidad mal formada, `tags` que no son un objeto, `timestamp` ilegible), código de almacén, semana en UTC, cobertura y clave de caché | No |
| `test_weekly_performance.py` | Huella, resumen por semana, ventana en semanas completas y señales de calidad | No |
| `test_subflows.py` | `compute_weekly_performance` y `check_weekly_performance_quality` ejecutados por separado en un servidor temporal de Prefect; sus parámetros no llevan los eventos | No |
| `test_pipeline_flow.py` | El flow completo contra `telemetry_test`: cifras iguales a un recuento independiente, segunda corrida en caché y sin cambios, evento tardío con histórico, fallo y reintento de la carga, reintentos solo de errores transitorios, pasos opcionales que fallan, candado y corridas huérfanas | Sí |

```sh
python -m pytest tests/pipelines/test_pipeline.py   # con el entorno de data/pipelines activado
```

Dashboard: `/reporting` en `uis/backoffice` («Weekly warehouse report» en la navegación), para Thomas y Ana. Lee `GET /reporting/weekly-warehouse-client-performance` (por defecto la semana calculada más reciente, con navegación a la anterior y la siguiente) y `GET /reporting/pipeline-runs/latest` (hora de actualización y cobertura). Muestra una tabla por KPI, con el nombre del BRIEFING (*Inbound Volume*, *Outbound Throughput*, *Stockout Frequency*, *Discrepancy Rate*), una fila por cliente y una columna por almacén, y la semana que cubren los datos. Lo que no se puede medir se muestra como texto, nunca como un 0: «Not tracked yet», «No data received» y, en la tasa, «No orders» cuando no hubo pedidos de salida. Helpers y tests en `uis/backoffice/src/services/reporting.ts` y `uis/backoffice/tests/reporting.test.ts`.

### 9.5 Mejoras de las preguntas de diseño

No añadimos mejoras nuevas en la Parte 3. Las que salieron de las preguntas de diseño ya estaban en la arquitectura y se conservan:

- el candado de concurrencia (pregunta de corridas concurrentes, §6.10);
- la cobertura por almacén para distinguir silencio de ausencia real (§6.4);
- la huella semanal para los eventos tardíos (§6.3).

### 9.6 Comprobaciones

Ejecutadas el 2026-11-30 contra el Supabase local; registros y capturas en [`data/eval/business_performance/README.md`](../eval/business_performance/README.md):

- `tests/pipelines`: 64 passed con la base `telemetry_test` (también los 9 del flow completo).
- Suite de la API: 220 passed y 30 skipped (los tests de telemetría que necesitan sus propias DSN de test, ajenos a este cambio). `tests/test_reporting.py`: 26 passed, 4 de ellos contra la base de test.
- Backoffice: 16 tests `node:test`, typecheck y build.
- `python data/pipelines/pipeline.py` sobre los datos reales: corrida `completed`, sin filas y la cobertura `not_instrumented`, porque ninguno de los cuatro eventos se emite todavía. Sobre `telemetry_test` con eventos sintéticos: 24 filas en cuatro semanas, iguales a un recuento independiente en SQL; la segunda corrida reutiliza la caché y no cambia nada.
- `POST /reporting/pipeline-runs` con un servidor de Prefect y el deployment servido: 202, 409 mientras la corrida estaba activa y 422 con una ventana demasiado larga.
- Dashboard de extremo a extremo (backoffice → `/api` → API → `reporting.*`) con un script de Playwright, con los datos sintéticos y con los reales.
- `telemetry_events` y `services/api/app/telemetry/analysis.py` no cambian.
