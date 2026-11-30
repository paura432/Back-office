"""Estado de los trabajos nocturnos en ``public.job_runs``.

Toda la persistencia de ``job_runs`` vive aquí; los scripts de ``scripts/`` solo
orquestan. Máquina de estados::

    pending -> processing -> completed
                          \\-> failed

El candado es el propio estado ``processing``: ``has_processing_lock`` lo
consulta y el índice único parcial ``job_runs_one_processing_per_job`` impide
que dos filas del mismo trabajo estén en ``processing`` a la vez, así que si dos
instancias pasan la comprobación al mismo tiempo, solo una consigue el paso a
``processing`` (``mark_processing`` devuelve ``False`` a la otra).

Cada función abre una conexión corta en autocommit: cada transición queda
confirmada en cuanto se hace y no depende de que el proceso termine bien.
"""
from __future__ import annotations

import os
from datetime import date, timedelta

import psycopg
from psycopg import errors
from psycopg.rows import dict_row

DSN_ENV = "JOB_RUNNER_DATABASE_DSN"
CONNECT_TIMEOUT_SECONDS = 10
MAX_ERROR_LENGTH = 2000

PENDING = "pending"
PROCESSING = "processing"
COMPLETED = "completed"
FAILED = "failed"


class JobRunError(RuntimeError):
    """Transición no permitida o fila inexistente."""


def _dsn(dsn: str | None) -> str:
    value = dsn or os.environ.get(DSN_ENV)
    if not value:
        raise JobRunError(f"{DSN_ENV} no está definida")
    return value


def _connect(dsn: str | None) -> psycopg.Connection:
    return psycopg.connect(_dsn(dsn), autocommit=True, connect_timeout=CONNECT_TIMEOUT_SECONDS,
                           row_factory=dict_row)


def _clip(message: str) -> str:
    message = message.strip() or "error sin mensaje"
    return message if len(message) <= MAX_ERROR_LENGTH else message[: MAX_ERROR_LENGTH - 3] + "..."


def create_run(job_name: str, target_date: date, *, dsn: str | None = None) -> int:
    """Crea la fila ``pending`` de una ejecución y devuelve su id."""
    with _connect(dsn) as conn:
        row = conn.execute(
            "insert into public.job_runs (job_name, target_date) values (%s, %s) returning id",
            (job_name, target_date),
        ).fetchone()
    return row["id"]


def mark_processing(run_id: int, *, dsn: str | None = None) -> bool:
    """``pending`` → ``processing`` y ``started_at``. Devuelve ``False`` si otra
    ejecución del mismo trabajo ya está en ``processing`` (el candado)."""
    with _connect(dsn) as conn:
        try:
            cur = conn.execute(
                "update public.job_runs set status = 'processing', started_at = now() "
                "where id = %s and status = 'pending'",
                (run_id,),
            )
        except errors.UniqueViolation:
            return False
    if cur.rowcount != 1:
        raise JobRunError(f"job_run {run_id} no existe o no está en pending")
    return True


def mark_completed(run_id: int, *, dsn: str | None = None) -> None:
    """``processing`` → ``completed`` y ``finished_at``."""
    with _connect(dsn) as conn:
        cur = conn.execute(
            "update public.job_runs set status = 'completed', finished_at = now() "
            "where id = %s and status = 'processing'",
            (run_id,),
        )
    if cur.rowcount != 1:
        raise JobRunError(f"job_run {run_id} no existe o no está en processing")


def mark_failed(run_id: int, error_message: str, *, dsn: str | None = None) -> None:
    """``pending`` o ``processing`` → ``failed``, con ``finished_at`` y el mensaje."""
    with _connect(dsn) as conn:
        cur = conn.execute(
            "update public.job_runs set status = 'failed', finished_at = now(), error_message = %s "
            "where id = %s and status in ('pending', 'processing')",
            (_clip(error_message), run_id),
        )
    if cur.rowcount != 1:
        raise JobRunError(f"job_run {run_id} no existe o ya terminó")


def has_processing_lock(job_name: str, *, dsn: str | None = None) -> bool:
    """``True`` si alguna ejecución de ``job_name`` está en ``processing``."""
    with _connect(dsn) as conn:
        row = conn.execute(
            "select exists (select 1 from public.job_runs where job_name = %s and status = 'processing') as locked",
            (job_name,),
        ).fetchone()
    return row["locked"]


def has_completed_for_date(job_name: str, target_date: date, *, dsn: str | None = None) -> bool:
    """``True`` si ya hay una ejecución ``completed`` de ``job_name`` para ese día."""
    with _connect(dsn) as conn:
        row = conn.execute(
            "select exists (select 1 from public.job_runs "
            "where job_name = %s and target_date = %s and status = 'completed') as done",
            (job_name, target_date),
        ).fetchone()
    return row["done"]


def fail_stale_runs(job_name: str, older_than: timedelta, *, dsn: str | None = None) -> list[int]:
    """Marca ``failed`` las filas ``pending`` o ``processing`` más antiguas que
    ``older_than``. Solo quedan así si el proceso murió sin poder ejecutar su
    ``finally`` (``SIGKILL``, apagado de la máquina); sin esto, un ``processing``
    huérfano bloquearía el trabajo para siempre."""
    with _connect(dsn) as conn:
        rows = conn.execute(
            "update public.job_runs set status = 'failed', finished_at = now(), "
            "error_message = 'stale: the process ended without closing the run' "
            "where job_name = %s and status in ('pending', 'processing') "
            "and coalesce(started_at, created_at) < now() - %s returning id",
            (job_name, older_than),
        ).fetchall()
    return [row["id"] for row in rows]


def get_run(run_id: int, *, dsn: str | None = None) -> dict | None:
    """Fila completa de una ejecución."""
    with _connect(dsn) as conn:
        return conn.execute("select * from public.job_runs where id = %s", (run_id,)).fetchone()
