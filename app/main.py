import secrets
import threading
import time
from collections import Counter, defaultdict, deque
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.database import Base, engine, get_db
from app.models import AppSetting, AuditLog, CollectionRun, Opportunity, PdfJob, User
from app.security import hash_password, verify_password
from app.services.collectors import _parse_datetime
from app.services.runtime import configure_daily_schedule, next_collection_text, run_collection_run, start_runtime, stop_runtime
from app.services.monthly_reports import list_monthly_reports, monthly_report_path, refresh_monthly_archive_for_opportunity
from app.services.product_classes import PRODUCT_CLASSES, normalize_product_class


app = FastAPI(title="Captação de Editais", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key,
                   same_site=settings.session_same_site, https_only=settings.session_https_only)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
login_failures = defaultdict(deque)
login_failures_lock = threading.Lock()


@app.on_event("startup")
def initialize():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "pdfs").mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    from app.database import SessionLocal
    with SessionLocal() as db:
        # Converte valores livres antigos para as classes padronizadas.
        for opportunity in db.scalars(select(Opportunity)).all():
            normalized_class = normalize_product_class(opportunity.product_area, opportunity.object_text)
            if opportunity.product_area != normalized_class:
                opportunity.product_area = normalized_class
        # Retoma PDFs interrompidos por reinicialização do servidor.
        for job in db.scalars(select(PdfJob).where(PdfJob.status == "Processando")).all():
            job.status = "Na fila"
        for run in db.scalars(select(CollectionRun).where(CollectionRun.status == "Processando")).all():
            run.status = "Falhou"
            run.error_message = "Servidor reiniciado durante a coleta; execute novamente."
        for run in db.scalars(select(CollectionRun).where(CollectionRun.status == "Na fila")).all():
            run.status = "Falhou"
            run.error_message = "Servidor reiniciado antes do início da coleta; execute novamente."
        db.commit()
    if settings.bootstrap_admin_password:
        with SessionLocal() as db:
            if not db.scalar(select(User).where(User.role == "admin")):
                db.add(User(username=settings.bootstrap_admin_username,
                            password_hash=hash_password(settings.bootstrap_admin_password), role="admin"))
                db.commit()
    start_runtime()


@app.on_event("shutdown")
def shutdown():
    stop_runtime()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    user = db.get(User, user_id) if user_id else None
    if not user or not user.active:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Acesso exclusivo do administrador")
    return user


def audit(db: Session, actor: User, action: str, details: str):
    db.add(AuditLog(actor_id=actor.id, action=action, details=details))


def page(request: Request, name: str, user: User | None = None, **context):
    token = request.session.setdefault("csrf", secrets.token_urlsafe(24))
    return templates.TemplateResponse(name, {"request": request, "user": user, "csrf": token, **context})


def check_csrf(request: Request, token: str):
    if not token or not secrets.compare_digest(token, request.session.get("csrf", "")):
        raise HTTPException(status_code=403, detail="Sessão inválida. Atualize a página e tente novamente.")


def opportunity_filters(q: str = "", modality: str = "", status: str = "", source: str = "", product_area: str = "",
                        start_date: date | None = None, end_date: date | None = None,
                        include_nonpertinent: bool = False):
    conditions = []
    if not status and not include_nonpertinent:
        conditions.append(Opportunity.status != "Não pertinente")
    if q.strip():
        term = f"%{q.strip()}%"
        conditions.append(or_(Opportunity.agency.ilike(term), Opportunity.object_text.ilike(term),
                              Opportunity.process_number.ilike(term), Opportunity.bid_number.ilike(term)))
    if modality:
        conditions.append(Opportunity.modality == modality)
    if status:
        conditions.append(Opportunity.status == status)
    if source:
        conditions.append(Opportunity.source.ilike(f"%{source.strip()}%"))
    if product_area:
        conditions.append(Opportunity.product_area == product_area)
    if start_date:
        conditions.append(Opportunity.publication_date >= start_date)
    if end_date:
        conditions.append(Opportunity.publication_date <= end_date)
    return conditions


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return page(request, "login.html", error=None)


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), csrf: str = Form(...), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    username = username.strip()
    client_ip = request.client.host if request.client else "unknown"
    throttle_key = f"{client_ip}:{username.casefold()}"
    now = time.monotonic()
    with login_failures_lock:
        attempts = login_failures[throttle_key]
        while attempts and now - attempts[0] > 900:
            attempts.popleft()
        if len(attempts) >= 8:
            return page(request, "login.html", error="Muitas tentativas. Aguarde 15 minutos e tente novamente.")
    user = db.scalar(select(User).where(User.username == username, User.active.is_(True)))
    if not user or not verify_password(password, user.password_hash):
        with login_failures_lock:
            login_failures[throttle_key].append(now)
        return page(request, "login.html", error="Usuário ou senha inválidos.")
    with login_failures_lock:
        login_failures.pop(throttle_key, None)
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["csrf"] = secrets.token_urlsafe(24)
    return RedirectResponse("/", status_code=303)


@app.post("/logout")
def logout(request: Request, csrf: str = Form(...)):
    check_csrf(request, csrf)
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, q: str = "", modality: str = "", status: str = "", source: str = "", product_area: str = "",
              start_date: date | None = None, end_date: date | None = None, page_number: int = 1,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    page_number = max(1, page_number)
    if product_area not in PRODUCT_CLASSES:
        product_area = ""
    conditions = opportunity_filters(q, modality, status, source, product_area, start_date, end_date)
    matching = db.scalar(select(func.count()).select_from(Opportunity).where(*conditions)) or 0
    opportunities = db.scalars(select(Opportunity).where(*conditions).order_by(desc(Opportunity.created_at))
                                .offset((page_number - 1) * 50).limit(50)).all()
    jobs = db.scalars(select(PdfJob).order_by(desc(PdfJob.created_at)).limit(8)).all()
    runs = db.scalars(select(CollectionRun).order_by(desc(CollectionRun.created_at)).limit(5)).all()
    kpi_conditions = opportunity_filters(q, modality, "", source, product_area, start_date, end_date,
                                         include_nonpertinent=True)
    counts = {status: db.scalar(select(func.count()).select_from(Opportunity).where(*kpi_conditions, Opportunity.status == status)) or 0
              for status in ["Pendente de revisão", "Aprovado para análise", "Não pertinente", "Possível duplicata", "Pronto para participação"]}
    class_rows = db.execute(select(Opportunity.product_area, func.count()).where(*conditions)
                            .group_by(Opportunity.product_area)).all()
    class_counts = Counter({label or "Não identificada": count for label, count in class_rows})
    class_total = sum(class_counts.values())
    class_chart = [{"label": label, "value": class_counts.get(label, 0),
                    "percent": round(class_counts.get(label, 0) * 100 / class_total) if class_total else 0}
                   for label in PRODUCT_CLASSES]
    agency_rows = db.execute(select(Opportunity.agency, func.count()).where(*conditions)
                              .group_by(Opportunity.agency).order_by(desc(func.count()), Opportunity.agency).limit(7)).all()
    agency_chart = [{"label": name or "Órgão não identificado", "value": value} for name, value in agency_rows]
    max_agency_value = max((item["value"] for item in agency_chart), default=0)
    for item in agency_chart:
        item["percent"] = round(item["value"] * 100 / max_agency_value) if max_agency_value else 0
    month_labels = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    current_index = today.year * 12 + today.month - 1
    month_starts = [((current_index - offset) // 12, (current_index - offset) % 12 + 1)
                    for offset in range(5, -1, -1)]
    trend_counts = Counter((published.year, published.month) for published in
                           db.scalars(select(Opportunity.publication_date).where(*conditions,
                               Opportunity.publication_date.is_not(None))).all())
    trend_chart = [{"label": f"{month_labels[m - 1]} {str(y)[-2:]}", "value": trend_counts.get((y, m), 0)}
                   for y, m in month_starts]
    max_trend_value = max((item["value"] for item in trend_chart), default=0)
    for item in trend_chart:
        item["percent"] = round(item["value"] * 100 / max_trend_value) if max_trend_value else 0
    setting = db.get(AppSetting, "collection_time")
    return page(request, "dashboard.html", user=user, opportunities=opportunities, counts=counts,
                collection_time=setting.value if setting else "Não configurado", q=q, modality=modality, status=status,
                product_area=product_area, product_classes=PRODUCT_CLASSES, class_chart=class_chart,
                class_total=class_total, agency_chart=agency_chart, trend_chart=trend_chart,
                source=source, start_date=start_date, end_date=end_date, page_number=page_number,
                total_pages=max(1, (matching + 49) // 50), matching=matching,
                next_execution=next_collection_text())


@app.get("/coleta", response_class=HTMLResponse)
def collection_page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    jobs = db.scalars(select(PdfJob).order_by(desc(PdfJob.created_at)).limit(12)).all()
    runs = db.scalars(select(CollectionRun).order_by(desc(CollectionRun.created_at)).limit(8)).all()
    setting = db.get(AppSetting, "collection_time")
    collection_busy = db.scalar(select(CollectionRun.id).where(
        CollectionRun.status.in_(["Na fila", "Processando"])).limit(1)) is not None
    return page(request, "collection.html", user=user, jobs=jobs, runs=runs,
                collection_time=setting.value if setting else "Não configurado",
                next_execution=next_collection_text(), collection_busy=collection_busy)

@app.post("/oportunidades")
def create_opportunity(request: Request, agency: str = Form(...), object_text: str = Form(...), source: str = Form("Manual"),
                       modality: str = Form(""), bid_number: str = Form(""), process_number: str = Form(""),
                       platform: str = Form(""), source_reference: str = Form(""), publication_date: str = Form(""), session_at: str = Form(""),
                       proposal_deadline: str = Form(""), csrf: str = Form(...),
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    if source not in {"Manual", "DIO-ES", "AMUNES", "Diário Oficial de Cariacica"}:
        raise HTTPException(400, "Fonte inválida.")
    pub_date = date.fromisoformat(publication_date) if publication_date else None
    session_date = _parse_datetime(session_at)
    deadline = _parse_datetime(proposal_deadline)
    row = Opportunity(source=source, agency=agency.strip(), object_text=object_text.strip(), modality=modality or None,
                      bid_number=bid_number or None, process_number=process_number or None,
                      platform=platform or None, source_reference=source_reference or None,
                      publication_date=pub_date, session_at=session_date,
                      proposal_deadline=deadline, status="Pendente de revisão")
    db.add(row)
    db.commit()
    refresh_monthly_archive_for_opportunity(row)
    return RedirectResponse("/", status_code=303)


@app.post("/oportunidades/{opportunity_id}/status")
def update_status(opportunity_id: int, request: Request, status: str = Form(...), note: str = Form(""),
                  product_area: str = Form(...), csrf: str = Form(...),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    allowed = {"Pendente de revisão", "Aprovado para análise", "Não pertinente", "Possível duplicata", "Pronto para participação"}
    if status not in allowed:
        raise HTTPException(400, "Status inválido")
    if product_area not in PRODUCT_CLASSES:
        raise HTTPException(400, "Classe de produto inválida")
    row = db.get(Opportunity, opportunity_id)
    if not row:
        raise HTTPException(404, "Oportunidade não encontrada")
    old = row.status
    old_class = row.product_area
    row.status, row.review_note, row.product_area = status, note or None, product_area
    audit(db, user, "revisao_oportunidade", f"Oportunidade {row.id}: status {old} -> {status}; classe {old_class or 'vazia'} -> {product_area}")
    db.commit()
    refresh_monthly_archive_for_opportunity(row)
    return RedirectResponse("/", status_code=303)


@app.post("/configuracoes/horario")
def set_collection_time(request: Request, collection_time: str = Form(...), csrf: str = Form(...),
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    try:
        hour, minute = (int(part) for part in collection_time.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(400, "Informe um horário válido no formato HH:MM.")
    setting = db.get(AppSetting, "collection_time")
    old = setting.value if setting else "Não configurado"
    if not setting:
        setting = AppSetting(key="collection_time", value=collection_time, updated_by=user.id)
        db.add(setting)
    else:
        setting.value, setting.updated_by = collection_time, user.id
    audit(db, user, "alteracao_horario_coleta", f"{old} -> {collection_time} (America/Sao_Paulo)")
    db.commit()
    configure_daily_schedule()
    return RedirectResponse("/coleta", status_code=303)


@app.post("/coleta/manual")
def manual_collection(request: Request, background: BackgroundTasks, csrf: str = Form(...),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    active_run = db.scalar(select(CollectionRun.id).where(
        CollectionRun.status.in_(["Na fila", "Processando"])).limit(1))
    if active_run is not None:
        return RedirectResponse("/coleta", status_code=303)
    run = CollectionRun(trigger="Manual", status="Na fila")
    db.add(run)
    db.flush()
    audit(db, user, "coleta_manual", f"Solicitou execução de coleta {run.id}")
    db.commit()
    background.add_task(run_collection_run, run.id)
    return RedirectResponse("/coleta", status_code=303)


@app.post("/pdfs")
async def upload_pdfs(request: Request, source: str = Form(...), files: list[UploadFile] = File(...), csrf: str = Form(...),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    if source not in {"DIO-ES", "AMUNES", "Diário Oficial de Cariacica"}:
        raise HTTPException(400, "Origem de Diário Oficial inválida.")
    today_start = datetime.now(ZoneInfo("America/Sao_Paulo")).replace(hour=0, minute=0, second=0, microsecond=0)
    used_today = db.scalar(select(func.count()).select_from(PdfJob).where(
        PdfJob.owner_id == user.id, PdfJob.created_at >= today_start
    )) or 0
    if used_today + len(files) > user.pdf_limit:
        remaining = max(0, user.pdf_limit - used_today)
        raise HTTPException(400, f"Seu limite diário é {user.pdf_limit} PDF(s); restam {remaining} hoje.")
    payloads = []
    total_size = 0
    for file in files:
        if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
            raise HTTPException(400, "Envie somente arquivos PDF.")
        payload = await file.read()
        if len(payload) > 100 * 1024 * 1024:
            raise HTTPException(400, f"O arquivo {file.filename} excede o limite de 100 MB.")
        total_size += len(payload)
        if total_size > 250 * 1024 * 1024:
            raise HTTPException(400, "O envio ultrapassa o limite total de 250 MB.")
        if not payload.startswith(b"%PDF-"):
            raise HTTPException(400, f"O arquivo {file.filename} não parece ser um PDF válido.")
        payloads.append((file.filename, payload))
    saved_paths = []
    try:
        for original_name, payload in payloads:
            safe_name = f"{secrets.token_hex(12)}.pdf"
            target = settings.data_dir / "pdfs" / safe_name
            target.write_bytes(payload)
            saved_paths.append(target)
            db.add(PdfJob(owner_id=user.id, original_name=Path(original_name).name, stored_path=str(target), source=source))
    except Exception:
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise
    audit(db, user, "envio_pdf", f"Enviou {len(files)} PDF(s) de {source}; processamento enfileirado")
    try:
        db.commit()
    except Exception:
        db.rollback()
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise
    return RedirectResponse("/coleta", status_code=303)


@app.post("/pdfs/{job_id}/retry")
def retry_pdf(job_id: int, request: Request, csrf: str = Form(...),
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    job = db.get(PdfJob, job_id)
    if not job or (job.owner_id != user.id and user.role != "admin"):
        raise HTTPException(404, "PDF não encontrado.")
    if job.status != "Falhou":
        raise HTTPException(400, "Somente PDFs com falha podem ser reenfileirados.")
    job.status, job.error_message = "Na fila", None
    audit(db, user, "reenvio_pdf", f"PDF {job.id} reenfileirado")
    db.commit()
    return RedirectResponse("/coleta", status_code=303)



@app.get("/relatorios-mensais", response_class=HTMLResponse)
def monthly_reports_page(request: Request, user: User = Depends(current_user)):
    return page(request, "monthly_reports.html", user=user, reports=list_monthly_reports())


@app.get("/relatorios-mensais/{year}/{month}")
def download_monthly_report(year: int, month: int, user: User = Depends(current_user)):
    try:
        path = monthly_report_path(year, month)
    except ValueError:
        raise HTTPException(404, "Relatório mensal não encontrado.")
    if not path.is_file():
        raise HTTPException(404, "Relatório mensal não encontrado.")
    return FileResponse(path, filename=path.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/admin/auditoria", response_class=HTMLResponse)
def audit_page(request: Request, page_number: int = 1, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page_number = max(1, page_number)
    total = db.scalar(select(func.count()).select_from(AuditLog)) or 0
    logs = db.scalars(select(AuditLog).order_by(desc(AuditLog.created_at))
                      .offset((page_number - 1) * 100).limit(100)).all()
    names = {u.id: u.username for u in db.scalars(select(User)).all()}
    return page(request, "audit.html", user=user, logs=logs, names=names, page_number=page_number,
                total_pages=max(1, (total + 99) // 100))


@app.post("/admin/usuarios")
def create_user(request: Request, username: str = Form(...), password: str = Form(...), role: str = Form(...), csrf: str = Form(...),
                admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    username = username.strip()
    if not username or role not in {"admin", "reviewer"} or len(password) < 12:
        raise HTTPException(400, "Use perfil válido e senha com pelo menos 12 caracteres.")
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(400, "Este usuário já existe.")
    new_user = User(username=username.strip(), password_hash=hash_password(password), role=role)
    db.add(new_user)
    audit(db, admin, "criacao_usuario", f"Conta {username.strip()} criada com perfil {role}")
    db.commit()
    return RedirectResponse("/admin/usuarios", status_code=303)


@app.get("/admin/usuarios", response_class=HTMLResponse)
def users_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.username)).all()
    pdf_days = db.get(AppSetting, "retention_pdf_days")
    opportunity_months = db.get(AppSetting, "retention_opportunity_months")
    return page(request, "users.html", user=admin, users=users,
                pdf_days=pdf_days.value if pdf_days else "7",
                opportunity_months=opportunity_months.value if opportunity_months else "4")


@app.post("/admin/usuarios/{user_id}/atualizar")
def update_user(user_id: int, request: Request, username: str = Form(...), role: str = Form(...), pdf_limit: int = Form(...),
                password: str = Form(""), active: str = Form(""), csrf: str = Form(...),
                admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    target = db.get(User, user_id)
    if not target or role not in {"admin", "reviewer"} or not 1 <= pdf_limit <= 100:
        raise HTTPException(400, "Dados de usuário inválidos.")
    username = username.strip()
    if not username or db.scalar(select(User).where(User.username == username, User.id != user_id)):
        raise HTTPException(400, "Nome de usuário vazio ou já utilizado.")
    target_active = active == "on"
    if target.role == "admin" and target.active and (role != "admin" or not target_active):
        admins = db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.active.is_(True))) or 0
        if admins <= 1:
            raise HTTPException(400, "Não é possível remover ou desativar o último administrador ativo.")
    target.username, target.role, target.pdf_limit = username, role, pdf_limit
    target.active = target_active
    password_changed = False
    if password:
        if len(password) < 12:
            raise HTTPException(400, "A senha deve ter pelo menos 12 caracteres.")
        target.password_hash = hash_password(password)
        password_changed = True
    audit(db, admin, "atualizacao_usuario", f"Conta {target.username} atualizada; perfil={role}, limite_pdf={pdf_limit}, ativo={target.active}, senha_redefinida={password_changed}")
    db.commit()
    return RedirectResponse("/admin/usuarios", status_code=303)


@app.post("/admin/retencao")
def set_retention(request: Request, pdf_days: int = Form(...), opportunity_months: int = Form(...), csrf: str = Form(...),
                  admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    if not 1 <= pdf_days <= 3650 or not 1 <= opportunity_months <= 120:
        raise HTTPException(400, "Informe até 3650 dias para PDFs e até 120 meses para editais.")
    changed = []
    for key, value in [("retention_pdf_days", pdf_days), ("retention_opportunity_months", opportunity_months)]:
        setting = db.get(AppSetting, key)
        old = setting.value if setting else "não definido"
        if not setting:
            db.add(AppSetting(key=key, value=str(value), updated_by=admin.id))
        else:
            setting.value, setting.updated_by = str(value), admin.id
        unit = "dias" if key == "retention_pdf_days" else "meses"
        changed.append(f"{key}: {old} -> {value} {unit}")
    audit(db, admin, "alteracao_retencao", "; ".join(changed))
    db.commit()
    return RedirectResponse("/admin/usuarios", status_code=303)


@app.get("/exportar.xlsx")
def export_xlsx(q: str = "", modality: str = "", status: str = "", source: str = "", product_area: str = "",
                start_date: date | None = None, end_date: date | None = None,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    from io import BytesIO
    from openpyxl import Workbook
    if product_area not in PRODUCT_CLASSES:
        product_area = ""
    conditions = opportunity_filters(q, modality, status, source, product_area, start_date, end_date)
    rows = db.scalars(select(Opportunity).where(*conditions).order_by(desc(Opportunity.created_at))).all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Oportunidades"
    sheet.append(["Órgão", "Plataforma", "Modalidade", "Pregão/Contratação", "Processo", "Objeto", "Publicação", "Sessão", "Prazo de propostas", "Classe do produto", "Status", "Fonte", "Referência da fonte", "Revisão"])
    def safe_cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        if hasattr(value, "astimezone") and getattr(value, "tzinfo", None) is not None:
            return value.astimezone(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None)
        return value
    for item in rows:
        sheet.append([safe_cell(item.agency), safe_cell(item.platform), safe_cell(item.modality),
                      safe_cell(item.bid_number), safe_cell(item.process_number), safe_cell(item.object_text),
                      item.publication_date, item.session_at, item.proposal_deadline,
                      safe_cell(item.product_area), safe_cell(item.status), safe_cell(item.source),
                      safe_cell(item.source_reference), safe_cell(item.review_note)])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for col, width in {"A": 35, "B": 22, "C": 25, "D": 20, "E": 24, "F": 70, "G": 16,
                        "H": 22, "I": 22, "J": 32, "K": 25, "L": 35, "M": 45, "N": 55}.items():
        sheet.column_dimensions[col].width = width
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(stream, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": "attachment; filename=oportunidades.xlsx"})


