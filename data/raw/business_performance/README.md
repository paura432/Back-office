# Eventos sintéticos del pipeline de desempeño de negocio

Ninguno de los cuatro eventos fuente del BRIEFING (`inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered`, `inventory_discrepancy_detected`) se emite todavía, así que el pipeline se prueba con eventos generados por `data/pipelines/business_performance/synthetic.py`. Llevan los campos mínimos del BRIEFING de telemetría para los eventos de inventario (`warehouse`, `client_id`, `product_id`, `product_category`, `quantity`) más `order_id` en las órdenes, tienen la forma de las filas de `public.telemetry_events` y no contienen datos personales.

`synthetic_events.jsonl` (no se versiona) es la copia de lo que se insertó en `telemetry_test` para las evidencias de `data/eval/business_performance/`. Se regenera igual, porque el generador es determinista:

```sh
uv run --project data/pipelines python -m data.pipelines.business_performance.synthetic \
  --start 2026-10-26 --end 2026-11-30 --jsonl data/raw/business_performance/synthetic_events.jsonl
```

Con ese periodo salen 279 eventos de 9 SKU, 3 clientes (`fashion-co`, `electrobrand`, `beautylab`), las 3 categorías y los 2 almacenes: órdenes de entrada y de salida, quiebres de stock y discrepancias, como piden los datos semilla del BRIEFING de telemetría. Incluyen pedidos reenviados con otro `eventId`, un evento sin `client_id` cada miércoles y parte de Los Ángeles con el código `los-angeles` del contrato actual.
