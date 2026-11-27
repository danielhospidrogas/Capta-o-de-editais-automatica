import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select, text

from app.database import SessionLocal, engine
from app.models import AppSetting, CollectionRun
from app.services.collectors import collect_all
from app.services.document_ai import cleanup_expired, pdf_worker, process_pdf_job
from app.services.monthly_reports import ensure_previous_month_archive, refresh_previous_month_archive_if_exists

BR_TZ = ZoneInfo("America/Sao_Paulo")
scheduler = BackgroundScheduler(timezone=BR_TZ, job_defaults={"coalesce": True, "max_instances": 1})
collection_lock = threading.Lock()
COLLECTION_ADVISORY_LOCK_KEY = 6721142026
pdf_stop = threading.Event()
pdf_thread = None


def _try_collection_guard():
    if engine.dialect.name == "postgresql":
        connection = engine.connect()
        try:
            acquired = connection.execute(
                text("SELECT pg_try_advisory_lock(:lock_key)"),
                {"lock_key": COLLECTION_ADVISORY_LOCK_KEY},
            ).scalar()
            connection.commit()
            if acquired:
                return ("postgres", connection)
        except Exception:
            connection.close()
            raise
        connection.close()
        return None
    return ("thread", None) if collection_lock.acquire(blocking=False) else None


def _release_collection_guard(guard):
    kind, connection = guard
    if kind == "thread":
        collection_lock.release()
        return
    try:
        connection.execute(
            text("SELECT pg_advisory_unlock(:lock_key)"),
            {"lock_key": COLLECTION_ADVISORY_LOCK_KEY},
        )
        connection.commit()
    except Exception:
        connection.invalidate()
    finally:
        connection.close()


def run_collection_run(run_id: int):
    guard = _try_collection_guard()
    if guard is None:
        with SessionLocal() as db:
            run = db.get(CollectionRun, run_id)
            if run:
                run.status = "Ignorada"
                run.error_message = "Já existe uma coleta na fila ou em andamento. Esta solicitação não foi iniciada."
                run.finished_at = datetime.now(BR_TZ)
                db.commit()
        return
    try:
        with SessionLocal() as db:
            run = db.get(CollectionRun, run_id)
            if not run:
                return
            run.status, run.started_at = "Processando", datetime.now(BR_TZ)
            db.commit()
            try:
                counts, errors = collect_all(db)
                refresh_previous_month_archive_if_exists()
                run.collected_count = sum(counts.values())
                run.error_message = "\n".join(errors)[:4000] or None
                run.status = "Concluído com avisos" if errors else "Concluído"
            except Exception as exc:
                db.rollback()
                run = db.get(CollectionRun, run_id)
                run.status, run.error_message = "Falhou", str(exc)[:4000]
            finally:
                run = db.get(CollectionRun, run_id)
                if run:
                    run.finished_at = datetime.now(BR_TZ)
                    db.commit()
    finally:
        _release_collection_guard(guard)


def _monthly_archive():
    ensure_previous_month_archive(force=True)


def _scheduled_collection():
    with SessionLocal() as db:
        run = CollectionRun(trigger="Agendada", status="Na fila")
        db.add(run)
        db.commit()
        run_id = run.id
    run_collection_run(run_id)


def configure_daily_schedule():
    with SessionLocal() as db:
        setting = db.get(AppSetting, "collection_time")
        value = setting.value if setting else ""
    if not value or ":" not in value:
        if scheduler.get_job("daily_collection"):
            scheduler.remove_job("daily_collection")
        return
    hour, minute = (int(part) for part in value.split(":", 1))
    scheduler.add_job(_scheduled_collection, CronTrigger(hour=hour, minute=minute, timezone=BR_TZ),
                      id="daily_collection", replace_existing=True)


def next_collection_text():
    job = scheduler.get_job("daily_collection") if scheduler.running else None
    if not job or not job.next_run_time:
        return "Não agendada"
    return job.next_run_time.astimezone(BR_TZ).strftime("%d/%m/%Y às %H:%M")


def enqueue_collection(trigger="Manual"):
    with SessionLocal() as db:
        run = CollectionRun(trigger=trigger, status="Na fila")
        db.add(run)
        db.commit()
        return run.id


def start_runtime():
    global pdf_thread
    if not scheduler.running:
        scheduler.add_job(cleanup_expired, "interval", hours=4, id="retention_cleanup", replace_existing=True)
        scheduler.add_job(_monthly_archive, CronTrigger(day=1, hour=0, minute=15, timezone=BR_TZ),
                          id="monthly_opportunity_archive", replace_existing=True)
        scheduler.start()
    try:
        ensure_previous_month_archive()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Falha ao recuperar relatório mensal pendente")
    configure_daily_schedule()
    if not pdf_thread or not pdf_thread.is_alive():
        pdf_stop.clear()
        pdf_thread = threading.Thread(target=pdf_worker, args=(pdf_stop,), name="pdf-queue-worker", daemon=True)
        pdf_thread.start()


def stop_runtime():
    pdf_stop.set()
    if scheduler.running:
        scheduler.shutdown(wait=False)


def enqueue_pdf(job_id: int):
    """Compatibility hook for deployments that prefer a direct job runner."""
    thread = threading.Thread(target=process_pdf_job, args=(job_id,), daemon=True)
    thread.start()
