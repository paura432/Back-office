"""Tests de ``scripts/nightly_export.py`` y ``services/job_runner``.

Las funciones puras se prueban siempre. Los tests con base de datos se ejecutan
si existen ``JOB_RUNNER_TEST_DSN`` (login miembro de ``job_runner_writer`` y
``telemetry_reader``) y ``JOB_RUNNER_TEST_ADMIN_DSN`` (rol con BYPASSRLS, para
sembrar ``telemetry_events`` y limpiar ``job_runs``), sobre una base
``telemetry_test`` con las migraciones aplicadas.

El script se lanza como proceso aparte, igual que lo hace cron, con un pipeline
de prueba (``NIGHTLY_EXPORT_PIPELINE_CMD``) y el CSV en una carpeta temporal.
``telemetry_events`` no admite borrados, así que cada test usa un día pasado al
azar.
"""
import csv
import json
import os
import random
import signal
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import nightly_export  # noqa: E402

from services import job_runner  # noqa: E402

DSN = os.environ.get("JOB_RUNNER_TEST_DSN")
ADMIN_DSN = os.environ.get("JOB_RUNNER_TEST_ADMIN_DSN")
needs_db = pytest.mark.skipif(not (DSN and ADMIN_DSN), reason="sin base de test (JOB_RUNNER_TEST_*_DSN)")

OK_PIPELINE = sys.executable + ' -c "print(\'{\\"run_id\\": \\"fake-{target_date}\\"}\')"'
FAILING_PIPELINE = f"{sys.executable} -c \"import sys; print('boom from pipeline', file=sys.stderr); sys.exit(3)\""
SLOW_PIPELINE = f"{sys.executable} -c \"import time; time.sleep(4); print('{{}}')\""
HANGING_PIPELINE = f"{sys.executable} -c \"import time; time.sleep(60)\""


# --- Sin base de datos -------------------------------------------------------------------


def test_default_target_date_is_yesterday_in_utc():
    # 00:30 del 1 de diciembre en Madrid sigue siendo 30 de noviembre en UTC.
    madrid = timezone(timedelta(hours=1))
    now = datetime(2026, 12, 1, 0, 30, tzinfo=madrid)
    assert nightly_export.resolve_target_date(None, now) == date(2026, 11, 29)
    assert nightly_export.resolve_target_date("  ", now) == date(2026, 11, 29)


def test_target_date_override():
    now = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    assert nightly_export.resolve_target_date("2025-01-15", now) == date(2025, 1, 15)


@pytest.mark.parametrize("value", ["2025-13-01", "15/01/2025", "ayer", "2026-11-30", "2026-12-25"])
def test_invalid_or_unfinished_target_date_is_rejected(value):
    now = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        nightly_export.resolve_target_date(value, now)


def test_csv_path_and_pipeline_command(monkeypatch, tmp_path):
    assert nightly_export.csv_path(date(2025, 1, 15), tmp_path) == tmp_path / "telemetry_2025-01-15.csv"
    monkeypatch.delenv("NIGHTLY_EXPORT_PIPELINE_CMD", raising=False)
    command = nightly_export.pipeline_command(date(2025, 1, 31))
    assert command[1].endswith("data/pipelines/pipeline.py")
    assert command[2:] == ["--start", "2025-01-31", "--end", "2025-02-01"]
    monkeypatch.setenv("NIGHTLY_EXPORT_PIPELINE_CMD", "echo {target_date} {next_date}")
    assert nightly_export.pipeline_command(date(2025, 1, 31)) == ["echo", "2025-01-31", "2025-02-01"]


def test_script_does_not_import_fastapi():
    # En un intérprete limpio: importar el script no carga FastAPI ni la API.
    code = ("import sys; sys.path.insert(0, 'scripts'); import nightly_export; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('fastapi', 'starlette', 'uvicorn', 'app')))")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


def test_unreachable_database_logs_and_exits_1(tmp_path):
    env = {**os.environ, "JOB_RUNNER_DATABASE_DSN": "postgresql://nobody:x@127.0.0.1:1/postgres",
           "TARGET_DATE": "2025-01-15", "NIGHTLY_EXPORT_RAW_DIR": str(tmp_path)}
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "nightly_export.py")], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 1
    assert "ERROR nightly_export status=failed reason=database_unavailable target_date=2025-01-15" in result.stdout
    assert "x@" not in result.stdout  # nunca la contraseña del DSN
    assert list(tmp_path.iterdir()) == []


def test_invalid_target_date_exits_2_without_touching_the_database():
    env = {**os.environ, "JOB_RUNNER_DATABASE_DSN": "postgresql://nobody:x@127.0.0.1:1/postgres",
           "TARGET_DATE": "2025-02-30"}
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "nightly_export.py")], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "ERROR nightly_export status=invalid_config" in result.stdout


# --- Con base de datos -------------------------------------------------------------------


@pytest.fixture
def db():
    with psycopg.connect(ADMIN_DSN, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("delete from public.job_runs where job_name = %s", (nightly_export.JOB_NAME,))
        yield conn
        conn.execute("delete from public.job_runs where job_name = %s", (nightly_export.JOB_NAME,))


@pytest.fixture
def day(db):
    """Un día pasado al azar con tres eventos de telemetría sembrados."""
    target = date(2001, 1, 1) + timedelta(days=random.randrange(0, 365 * 20))
    base = datetime.combine(target, datetime.min.time(), tzinfo=timezone.utc)
    events = [
        (uuid.uuid4(), "page_viewed", base + timedelta(hours=1), "backoffice",
         {"schemaVersion": "1.0.0", "path": "/inventory"}),
        (uuid.uuid4(), "inventory_movement_recorded", base + timedelta(hours=12), "backend",
         {"schemaVersion": "1.0.0", "sku": "TS-M-001", "warehouse": "zaragoza",
          "quantity_delta": 5, "quantity_after": 12}),
        (uuid.uuid4(), "page_viewed", base + timedelta(hours=23, minutes=59), "backoffice",
         {"schemaVersion": "1.0.0", "path": "/telemetry"}),
    ]
    with db.cursor() as cur:
        for event_id, event_type, ts, service, tags in events:
            cur.execute(
                "insert into public.telemetry_events (event_id, event_type, \"timestamp\", service, session_id, "
                "user_id, request_id, tags) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                (event_id, event_type, ts, service, str(uuid.uuid4()), None, None, json.dumps(tags)),
            )
        # Un evento del día siguiente que no debe entrar en el CSV.
        cur.execute(
            "insert into public.telemetry_events (event_id, event_type, \"timestamp\", service, tags) "
            "values (%s, 'page_viewed', %s, 'backoffice', %s)",
            (uuid.uuid4(), base + timedelta(days=1), json.dumps({"schemaVersion": "1.0.0", "path": "/"})),
        )
    return target, [str(e[0]) for e in events]


def run_script(target: date, raw_dir: Path, pipeline_cmd: str, wait: bool = True):
    env = {**os.environ, "JOB_RUNNER_DATABASE_DSN": DSN, "TARGET_DATE": target.isoformat(),
           "NIGHTLY_EXPORT_RAW_DIR": str(raw_dir), "NIGHTLY_EXPORT_PIPELINE_CMD": pipeline_cmd}
    args = [sys.executable, str(ROOT / "scripts" / "nightly_export.py")]
    if not wait:
        return subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def job_rows(db, target: date | None = None) -> list[dict]:
    if target is None:
        return db.execute("select * from public.job_runs where job_name = %s order by id",
                          (nightly_export.JOB_NAME,)).fetchall()
    return db.execute("select * from public.job_runs where job_name = %s and target_date = %s order by id",
                      (nightly_export.JOB_NAME, target)).fetchall()


@needs_db
def test_successful_run_exports_csv_and_completes(db, day, tmp_path):
    target, event_ids = day
    result = run_script(target, tmp_path, OK_PIPELINE)

    assert result.returncode == 0, result.stdout + result.stderr
    [row] = job_rows(db, target)
    assert row["status"] == "completed"
    assert row["started_at"] <= row["finished_at"] and row["created_at"] <= row["started_at"]
    assert row["error_message"] is None

    with (tmp_path / f"telemetry_{target}.csv").open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["event_id"] for r in rows] == event_ids
    assert rows[1]["schema_version"] == "1.0.0"
    assert json.loads(rows[1]["properties"])["warehouse"] == "zaragoza"
    assert rows[0]["timestamp"].endswith("Z")

    lines = result.stdout.splitlines()
    assert any(" INFO nightly_export status=processing " in l and f"target_date={target}" in l for l in lines)
    assert any(" INFO nightly_export status=exported " in l and "rows=3" in l for l in lines)
    assert any(" INFO nightly_export status=completed " in l and f"target_date={target}" in l for l in lines)
    assert all(l[:20].endswith("Z") for l in lines)


@needs_db
def test_second_run_same_day_is_skipped(db, day, tmp_path):
    target, _ = day
    assert run_script(target, tmp_path, OK_PIPELINE).returncode == 0
    path = tmp_path / f"telemetry_{target}.csv"
    first_mtime = path.stat().st_mtime_ns

    # Si se relanzara el pipeline, este comando fallaría.
    second = run_script(target, tmp_path, FAILING_PIPELINE)

    assert second.returncode == 0
    assert "status=skipped reason=duplicate" in second.stdout
    assert [r["status"] for r in job_rows(db, target)] == ["completed"]
    assert path.stat().st_mtime_ns == first_mtime


@needs_db
def test_existing_csv_is_not_rewritten(db, day, tmp_path):
    target, _ = day
    path = tmp_path / f"telemetry_{target}.csv"
    path.write_text("previous export\n")

    result = run_script(target, tmp_path, OK_PIPELINE)

    assert result.returncode == 0
    assert "status=export_skipped reason=file_exists" in result.stdout
    assert path.read_text() == "previous export\n"
    assert job_rows(db, target)[0]["status"] == "completed"


@needs_db
def test_pipeline_failure_leaves_failed_not_processing(db, day, tmp_path):
    target, _ = day
    result = run_script(target, tmp_path, FAILING_PIPELINE)

    assert result.returncode == 1
    [row] = job_rows(db, target)
    assert row["status"] == "failed"
    assert row["finished_at"] is not None
    assert "pipeline exit code 3: boom from pipeline" in row["error_message"]
    assert " ERROR nightly_export status=failed " in result.stdout
    # El CSV se exportó antes del fallo y la siguiente ejecución lo reutiliza.
    assert (tmp_path / f"telemetry_{target}.csv").exists()

    retry = run_script(target, tmp_path, OK_PIPELINE)
    assert retry.returncode == 0
    assert "status=export_skipped" in retry.stdout
    assert [r["status"] for r in job_rows(db, target)] == ["failed", "completed"]


@needs_db
def test_sigterm_during_pipeline_marks_failed(db, day, tmp_path):
    target, _ = day
    proc = run_script(target, tmp_path, HANGING_PIPELINE, wait=False)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not any(r["status"] == "processing" for r in job_rows(db, target)):
        time.sleep(0.2)
    proc.send_signal(signal.SIGTERM)
    proc.communicate(timeout=30)

    assert proc.returncode != 0
    [row] = job_rows(db, target)
    assert row["status"] == "failed"
    assert "SystemExit" in row["error_message"]


@needs_db
def test_processing_row_blocks_other_instances(db, day, tmp_path):
    target, _ = day
    other_day = target - timedelta(days=1)
    holder = job_runner.create_run(nightly_export.JOB_NAME, other_day, dsn=DSN)
    assert job_runner.mark_processing(holder, dsn=DSN)

    result = run_script(target, tmp_path, OK_PIPELINE)

    assert result.returncode == 0
    assert "status=cancelled reason=processing_lock" in result.stdout
    assert job_rows(db, target) == []
    assert not (tmp_path / f"telemetry_{target}.csv").exists()
    job_runner.mark_completed(holder, dsn=DSN)


@needs_db
def test_two_simultaneous_instances_run_once(db, day, tmp_path):
    target, _ = day
    procs = [run_script(target, tmp_path, SLOW_PIPELINE, wait=False) for _ in range(2)]
    outputs = [p.communicate(timeout=60)[0] for p in procs]

    assert [p.returncode for p in procs] == [0, 0]
    joined = "\n".join(outputs)
    assert joined.count("status=completed") == 1
    assert joined.count("status=cancelled reason=processing_lock") == 1
    statuses = [r["status"] for r in job_rows(db, target)]
    assert statuses.count("completed") == 1
    assert "processing" not in statuses and "pending" not in statuses


@needs_db
def test_unique_index_allows_one_processing_row(db):
    first = job_runner.create_run(nightly_export.JOB_NAME, date(2000, 1, 1), dsn=DSN)
    second = job_runner.create_run(nightly_export.JOB_NAME, date(2000, 1, 2), dsn=DSN)
    assert job_runner.mark_processing(first, dsn=DSN)
    assert job_runner.has_processing_lock(nightly_export.JOB_NAME, dsn=DSN)
    assert not job_runner.mark_processing(second, dsn=DSN)

    job_runner.mark_failed(first, "test", dsn=DSN)
    assert not job_runner.has_processing_lock(nightly_export.JOB_NAME, dsn=DSN)
    assert job_runner.mark_processing(second, dsn=DSN)
    job_runner.mark_completed(second, dsn=DSN)
    assert job_runner.has_completed_for_date(nightly_export.JOB_NAME, date(2000, 1, 2), dsn=DSN)
    assert not job_runner.has_completed_for_date(nightly_export.JOB_NAME, date(2000, 1, 1), dsn=DSN)


@needs_db
def test_invalid_transitions_are_rejected(db):
    run_id = job_runner.create_run(nightly_export.JOB_NAME, date(2000, 2, 1), dsn=DSN)
    with pytest.raises(job_runner.JobRunError):
        job_runner.mark_completed(run_id, dsn=DSN)  # pending → completed no existe
    assert job_runner.mark_processing(run_id, dsn=DSN)
    job_runner.mark_completed(run_id, dsn=DSN)
    with pytest.raises(job_runner.JobRunError):
        job_runner.mark_failed(run_id, "late", dsn=DSN)  # ya terminó


@needs_db
def test_stale_processing_row_is_failed(db, day, tmp_path):
    target, _ = day
    zombie = job_runner.create_run(nightly_export.JOB_NAME, target - timedelta(days=3), dsn=DSN)
    assert job_runner.mark_processing(zombie, dsn=DSN)
    db.execute("update public.job_runs set started_at = now() - interval '7 hours' where id = %s", (zombie,))

    result = run_script(target, tmp_path, OK_PIPELINE)

    assert result.returncode == 0
    assert f"status=stale_runs_failed run_ids={zombie}" in result.stdout
    assert job_runner.get_run(zombie, dsn=DSN)["status"] == "failed"
    assert job_rows(db, target)[0]["status"] == "completed"
