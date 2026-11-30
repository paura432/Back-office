"""Trabajo nocturno de telemetría (ticket DEV-53).

Para el día objetivo (``TARGET_DATE=YYYY-MM-DD`` o, por defecto, ayer en UTC):

1. exporta las filas de ``public.telemetry_events`` de ese día a
   ``data/raw/telemetry_YYYY-MM-DD.csv`` si el archivo aún no existe (copia de
   auditoría: el pipeline no la lee);
2. lanza como subproceso el pipeline de desempeño de negocio
   (``data/pipelines/pipeline.py --start D --end D+1``), que lee de la base de
   datos y registra sus fases en ``reporting.pipeline_runs``;
3. deja la ejecución en ``public.job_runs`` (``pending → processing →
   completed | failed``) a través de ``services/job_runner``.

Es un proceso independiente de la API: no importa nada de FastAPI. Lo dispara
el crontab del sistema (``scripts/nightly_export.sh``).

Uso, desde la raíz del repositorio::

    uv run --project data/pipelines --frozen python scripts/nightly_export.py
    TARGET_DATE=2026-11-06 uv run --project data/pipelines --frozen python scripts/nightly_export.py

Variables: ``JOB_RUNNER_DATABASE_DSN`` (rol miembro de ``job_runner_writer`` y
``telemetry_reader``), las ``BUSINESS_PERFORMANCE_*_DSN`` del pipeline,
``TARGET_DATE`` opcional y, para pruebas, ``NIGHTLY_EXPORT_PIPELINE_CMD`` (otro
comando de pipeline, con ``{target_date}`` y ``{next_date}``) y
``NIGHTLY_EXPORT_RAW_DIR`` (otra carpeta para el CSV).

Códigos de salida: 0 completado, omitido por duplicado o cancelado por el
candado; 1 fallido; 2 configuración inválida (no se crea fila).
"""
from __future__ import annotations

import csv
import json
import logging
import os
import shlex
import signal
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from services import job_runner  # noqa: E402

JOB_NAME = "nightly_export"
RAW_DIR = Path(os.environ.get("NIGHTLY_EXPORT_RAW_DIR") or ROOT / "data" / "raw")
PIPELINE_TIMEOUT_SECONDS = int(os.environ.get("NIGHTLY_EXPORT_PIPELINE_TIMEOUT", "3600"))
# Una fila pending/processing más antigua que esto es de un proceso que murió
# sin cerrar su ejecución (SIGKILL, apagado). Holgura amplia sobre el timeout.
STALE_AFTER = timedelta(hours=6)
CSV_COLUMNS = ["event_id", "timestamp", "service", "event_type", "session_id", "user_id",
               "request_id", "schema_version", "properties"]

logger = logging.getLogger(JOB_NAME)


class UTCFormatter(logging.Formatter):
    converter = time.gmtime

    def formatTime(self, record, datefmt=None):  # noqa: N802 (API de logging)
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", self.converter(record.created))


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(UTCFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.handlers[:] = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False


def log(level: int, status: str, **fields) -> None:
    """Una línea por evento: siempre ``status`` y, si se conoce, ``target_date``."""
    parts = [f"status={status}"]
    for key, value in fields.items():
        if value is None:
            continue
        text = str(value)
        parts.append(f"{key}={json.dumps(text) if (' ' in text or not text) else text}")
    logger.log(level, " ".join(parts))


def resolve_target_date(env_value: str | None, now: datetime) -> date:
    """``TARGET_DATE`` si está definida; si no, ayer en UTC. Rechaza hoy y
    fechas futuras: el día aún no ha terminado y quedaría marcado como hecho."""
    today = now.astimezone(timezone.utc).date()
    if env_value is None or not env_value.strip():
        return today - timedelta(days=1)
    try:
        target = date.fromisoformat(env_value.strip())
    except ValueError as exc:
        raise ValueError(f"TARGET_DATE inválida {env_value!r}: se espera YYYY-MM-DD") from exc
    if target >= today:
        raise ValueError(f"TARGET_DATE {target} no ha terminado en UTC (hoy es {today})")
    return target


def csv_path(target_date: date, raw_dir: Path = RAW_DIR) -> Path:
    return raw_dir / f"telemetry_{target_date.isoformat()}.csv"


def export_csv(dsn: str, target_date: date, path: Path) -> int:
    """Escribe los eventos del día UTC en ``path`` y devuelve cuántos son.
    Escribe primero en un temporal y lo renombra: un fallo a mitad no deja un
    CSV parcial que la siguiente ejecución daría por bueno."""
    start = datetime.combine(target_date, datetime.min.time(), tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    rows = 0
    try:
        with psycopg.connect(dsn, connect_timeout=10) as conn, conn.cursor() as cur, \
                tmp.open("w", newline="", encoding="utf-8") as fh:
            cur.execute(
                'select event_id, "timestamp", service, event_type, session_id, user_id, request_id, tags '
                "from public.telemetry_events "
                'where "timestamp" >= %s and "timestamp" < %s order by "timestamp", event_id',
                (start, end),
            )
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(CSV_COLUMNS)
            for event_id, ts, service, event_type, session_id, user_id, request_id, tags in cur:
                properties = dict(tags or {})
                schema_version = properties.pop("schemaVersion", "")
                writer.writerow([
                    event_id,
                    ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    service, event_type, session_id or "", user_id or "", request_id or "",
                    schema_version,
                    json.dumps(properties, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                ])
                rows += 1
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return rows


def _shown(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def pipeline_command(target_date: date) -> list[str]:
    next_date = target_date + timedelta(days=1)
    override = os.environ.get("NIGHTLY_EXPORT_PIPELINE_CMD")
    if override:
        # replace y no str.format: el comando puede llevar otras llaves (JSON).
        return [part.replace("{target_date}", target_date.isoformat()).replace("{next_date}", next_date.isoformat())
                for part in shlex.split(override)]
    return [sys.executable, str(ROOT / "data" / "pipelines" / "pipeline.py"),
            "--start", target_date.isoformat(), "--end", next_date.isoformat()]


def run_pipeline(target_date: date) -> str | None:
    """Ejecuta el pipeline y devuelve su ``run_id`` si lo imprime. Lanza
    ``RuntimeError`` si termina con un código distinto de 0."""
    command = pipeline_command(target_date)
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                            timeout=PIPELINE_TIMEOUT_SECONDS, check=False)
    # La salida completa del pipeline (logs de Prefect) va al log del cron.
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        last = next((line.strip() for line in reversed(result.stderr.splitlines()) if line.strip()), "")
        raise RuntimeError(f"pipeline exit code {result.returncode}" + (f": {last}" if last else ""))
    try:
        return json.loads(result.stdout).get("run_id")
    except (json.JSONDecodeError, AttributeError):
        return None


def _raise_on_sigterm(signum, frame):  # noqa: ARG001
    # cron o un `kill` normal envían SIGTERM: lo convertimos en excepción para
    # que el except/finally cierre la fila en failed en vez de dejarla zombi.
    raise SystemExit(128 + signum)


def main() -> int:
    configure_logging()
    signal.signal(signal.SIGTERM, _raise_on_sigterm)

    try:
        target_date = resolve_target_date(os.environ.get("TARGET_DATE"), datetime.now(timezone.utc))
        dsn = os.environ.get(job_runner.DSN_ENV)
        if not dsn:
            raise ValueError(f"{job_runner.DSN_ENV} no está definida")
    except ValueError as exc:
        log(logging.ERROR, "invalid_config", error=str(exc))
        return 2

    try:
        stale = job_runner.fail_stale_runs(JOB_NAME, STALE_AFTER, dsn=dsn)
        if stale:
            log(logging.WARNING, "stale_runs_failed", run_ids=",".join(map(str, stale)))

        if job_runner.has_processing_lock(JOB_NAME, dsn=dsn):
            log(logging.INFO, "cancelled", reason="processing_lock", target_date=target_date)
            return 0
        if job_runner.has_completed_for_date(JOB_NAME, target_date, dsn=dsn):
            log(logging.INFO, "skipped", reason="duplicate", target_date=target_date)
            return 0

        run_id = job_runner.create_run(JOB_NAME, target_date, dsn=dsn)
        if not job_runner.mark_processing(run_id, dsn=dsn):
            # Otra instancia pasó la comprobación a la vez y llegó antes a
            # processing. Esta fila no hizo nada: se cierra para no dejarla pending.
            job_runner.mark_failed(run_id, "cancelled: another nightly_export run holds the processing lock", dsn=dsn)
            log(logging.INFO, "cancelled", reason="processing_lock", run_id=run_id, target_date=target_date)
            return 0
    except psycopg.Error as exc:
        # Sin base de datos no hay fila que cerrar: solo queda el log y el código de salida.
        log(logging.ERROR, "failed", reason="database_unavailable", target_date=target_date,
            error=f"{type(exc).__name__}: {exc}")
        return 1
    log(logging.INFO, "processing", run_id=run_id, target_date=target_date)

    closed = False
    try:
        path = csv_path(target_date)
        if path.exists():
            log(logging.INFO, "export_skipped", reason="file_exists", run_id=run_id,
                target_date=target_date, file=_shown(path))
        else:
            rows = export_csv(dsn, target_date, path)
            log(logging.INFO, "exported", run_id=run_id, target_date=target_date,
                rows=rows, file=_shown(path))

        pipeline_run_id = run_pipeline(target_date)
        log(logging.INFO, "pipeline_completed", run_id=run_id, target_date=target_date,
            pipeline_run_id=pipeline_run_id)

        job_runner.mark_completed(run_id, dsn=dsn)
        closed = True
        log(logging.INFO, "completed", run_id=run_id, target_date=target_date)
        return 0
    except BaseException as exc:  # también SystemExit (SIGTERM) y KeyboardInterrupt
        message = f"{type(exc).__name__}: {exc}"
        try:
            job_runner.mark_failed(run_id, message, dsn=dsn)
            closed = True
        finally:
            log(logging.ERROR, "failed", run_id=run_id, target_date=target_date, error=message)
        if isinstance(exc, Exception):
            return 1
        raise
    finally:
        if not closed:
            # Último intento si mark_completed o mark_failed fallaron (p. ej. la
            # base de datos cayó justo al final). Si tampoco puede, la fila la
            # cierra fail_stale_runs en una ejecución posterior.
            try:
                job_runner.mark_failed(run_id, "run ended without a final status", dsn=dsn)
            except Exception as exc:  # noqa: BLE001
                log(logging.ERROR, "close_failed", run_id=run_id, target_date=target_date, error=str(exc))


if __name__ == "__main__":
    sys.exit(main())
