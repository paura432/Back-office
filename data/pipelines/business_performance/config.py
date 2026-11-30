"""Parámetros del pipeline de desempeño de negocio que no son secretos.

Van en el código, versionados con ``PIPELINE_VERSION`` (PIPELINE_DESIGN.md
§4.4). Los DSN no: se leen de variables de entorno o de bloques ``Secret`` de
Prefect (ver ``pipeline.py``).
"""
from datetime import date, timedelta

FLOW_NAME = "business-performance"
DEPLOYMENT_NAME = "business-performance-weekly"
DEPLOYMENT_PATH = f"{FLOW_NAME}/{DEPLOYMENT_NAME}"
# Lunes a las 04:00 UTC. La semana UTC lleva 4 horas cerrada; son las 05:00 en
# Zaragoza y el domingo por la noche en Los Ángeles, así que el reporte está
# fresco el lunes por la mañana en los dos almacenes (BRIEFING, frecuencia
# semanal).
DEPLOYMENT_CRON = "0 4 * * 1"

PIPELINE_VERSION = "2.0.0"

AUDIT_WEEKS = 5  # semanas cerradas cuya huella se compara para detectar eventos tardíos
DEDUPE_LOOKBACK_DAYS = 7  # lectura previa a la ventana para deduplicar pedidos reenviados
MAX_WINDOW_WEEKS = 13  # ventana explícita máxima (CLI, API)

# Clave de pg_try_advisory_lock: una sola corrida a la vez (§6.10).
LOCK_KEY = 7_340_211_601

SOURCE_DSN_ENV = "BUSINESS_PERFORMANCE_SOURCE_DSN"
REPORTING_DSN_ENV = "BUSINESS_PERFORMANCE_REPORTING_DSN"
SOURCE_DSN_BLOCK = "business-performance-source-dsn"
REPORTING_DSN_BLOCK = "business-performance-reporting-dsn"
READ_DSN_ENV = "REPORTING_READ_DATABASE_DSN"  # API: rol con reporting_reader
EVAL_DIR_ENV = "BUSINESS_PERFORMANCE_EVAL_DIR"


class InvalidWindow(ValueError):
    """Ventana de recálculo no válida."""


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def resolve_window(window_start: date | None, window_end: date | None, today: date) -> tuple[date, date]:
    """Ventana en semanas ISO completas, ``[lunes, lunes)``.

    Sin fechas, la última semana cerrada. Con fechas (cualquier día), las
    semanas que contienen ``[window_start, window_end)``: el inicio baja a su
    lunes y el fin sube al lunes siguiente al último día. Así
    ``--start D --end D+1`` recalcula la semana de ``D``. Las dos o ninguna,
    inicio anterior al fin, como mucho hasta la semana en curso y 13 semanas.
    """
    this_monday = monday(today)
    if window_start is None and window_end is None:
        return this_monday - timedelta(weeks=1), this_monday
    if window_start is None or window_end is None:
        raise InvalidWindow("window_start and window_end must be given together")
    if window_start >= window_end:
        raise InvalidWindow("window_start must be before window_end")
    start = monday(window_start)
    end = monday(window_end - timedelta(days=1)) + timedelta(weeks=1)
    if end > this_monday + timedelta(weeks=1):
        raise InvalidWindow("The window cannot go beyond the current week (UTC)")
    if (end - start).days // 7 > MAX_WINDOW_WEEKS:
        raise InvalidWindow(f"The window cannot exceed {MAX_WINDOW_WEEKS} weeks")
    return start, end
