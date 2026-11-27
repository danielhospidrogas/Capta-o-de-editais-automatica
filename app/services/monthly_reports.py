from calendar import monthrange
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo
import logging
import re

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, or_, select

from app.config import settings
from app.database import SessionLocal
from app.models import Opportunity

BR_TZ = ZoneInfo("America/Sao_Paulo")
logger = logging.getLogger(__name__)
_report_lock = Lock()
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro"]
HEADERS = ["Órgão", "UF", "Município", "Plataforma", "Modalidade",
           "Número do pregão/contratação", "Número do processo", "Objeto",
           "Publicação", "Sessão", "Prazo de propostas", "Classe do produto",
           "Pertinente à empresa?", "Status da revisão", "Fonte",
           "Referência do documento", "Observação do revisor"]
NAVY, TEAL, LINE, INK, MUTED = "15384F", "087F7D", "DCE6EB", "203C4E", "607888"


def reports_root():
    return settings.data_dir / "relatorios_mensais"


def monthly_report_path(year: int, month: int):
    if not 2000 <= year <= 9999 or not 1 <= month <= 12:
        raise ValueError("Competência inválida")
    return reports_root() / f"{year:04d}" / f"{year:04d}-{month:02d}_oportunidades.xlsx"


def _next_month(year, month):
    return date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)


def _month_condition(year, month):
    start = date(year, month, 1)
    end = _next_month(year, month)
    start_dt = datetime.combine(start, time.min, tzinfo=BR_TZ)
    end_dt = datetime.combine(end, time.min, tzinfo=BR_TZ)
    return or_(
        and_(Opportunity.publication_date >= start, Opportunity.publication_date < end),
        and_(Opportunity.publication_date.is_(None),
             Opportunity.created_at >= start_dt, Opportunity.created_at < end_dt),
    )


def _pertinence(status):
    if status == "Não pertinente":
        return "Não"
    if status in {"Aprovado para análise", "Pronto para participação"}:
        return "Sim"
    return "Em revisão"


def _safe(value):
    if isinstance(value, str):
        value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32767]
        if value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
    if isinstance(value, datetime) and value.tzinfo:
        return value.astimezone(BR_TZ).replace(tzinfo=None)
    return value


def _header(ws, row, last_col):
    for col in range(1, last_col + 1):
        cell = ws.cell(row, col)
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = Border(bottom=Side(style="medium", color=TEAL))


def _rows(db, year, month):
    return db.scalars(
        select(Opportunity).where(_month_condition(year, month))
        .order_by(Opportunity.publication_date.asc(), Opportunity.created_at.asc(), Opportunity.id.asc())
    ).all()


def generate_monthly_report(year: int, month: int, force: bool = False):
    path = monthly_report_path(year, month)
    with _report_lock:
        if path.exists() and not force:
            return path
        with SessionLocal() as db:
            rows = _rows(db, year, month)

        wb = Workbook()
        summary = wb.active
        summary.title = "Resumo"
        summary.sheet_view.showGridLines = False
        summary.merge_cells("A1:D1")
        summary["A1"] = f"RELATÓRIO MENSAL DE OPORTUNIDADES - {MONTHS[month - 1].upper()} {year}"
        summary["A1"].fill = PatternFill("solid", fgColor=NAVY)
        summary["A1"].font = Font(name="Aptos Display", size=15, bold=True, color="FFFFFF")
        summary["A1"].alignment = Alignment(vertical="center")
        summary.row_dimensions[1].height = 34
        summary.merge_cells("A2:D2")
        summary["A2"] = f"Gerado em {datetime.now(BR_TZ).strftime('%d/%m/%Y às %H:%M')} · horário de Brasília"
        summary["A2"].font = Font(name="Aptos", size=9, italic=True, color=MUTED)
        summary.row_dimensions[2].height = 22
        summary.append([])
        summary.append(["INDICADOR", "QUANTIDADE"])
        _header(summary, 4, 2)
        yes = sum(_pertinence(r.status) == "Sim" for r in rows)
        no = sum(_pertinence(r.status) == "Não" for r in rows)
        pending = len(rows) - yes - no
        metrics = [("Oportunidades captadas", len(rows)), ("Pertinentes à empresa", yes),
                   ("Não pertinentes", no), ("Em revisão", pending)]
        for record in metrics:
            summary.append(list(record))
        summary["A10"] = "Por status da revisão"
        summary["A10"].font = Font(name="Aptos", size=11, bold=True, color=NAVY)
        summary.append(["Status", "Quantidade"])
        _header(summary, 11, 2)
        for label, count in sorted(Counter(r.status or "Sem status" for r in rows).items()):
            summary.append([label, count])
        summary.column_dimensions["A"].width = 42
        summary.column_dimensions["B"].width = 20
        summary.column_dimensions["C"].width = 18
        summary.column_dimensions["D"].width = 18
        for row_idx in range(5, summary.max_row + 1):
            for cell in summary[row_idx]:
                cell.font = Font(name="Aptos", size=10, color=INK)
                cell.border = Border(bottom=Side(style="hair", color=LINE))
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            summary.row_dimensions[row_idx].height = 23
        summary.freeze_panes = "A5"
        summary.sheet_properties.pageSetUpPr.fitToPage = True
        summary.page_setup.orientation = "portrait"
        summary.page_setup.fitToWidth = 1
        summary.page_setup.fitToHeight = 1
        summary.print_area = f"A1:D{summary.max_row}"

        ws = wb.create_sheet("Oportunidades")
        ws.sheet_view.showGridLines = False
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))
        title = ws.cell(1, 1, f"OPORTUNIDADES - {MONTHS[month - 1].upper()} {year}")
        title.fill = PatternFill("solid", fgColor=NAVY)
        title.font = Font(name="Aptos Display", size=14, bold=True, color="FFFFFF")
        ws.row_dimensions[1].height = 32
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(HEADERS))
        ws.cell(2, 1, "Pertinência indicada pelo revisor; itens sem decisão aparecem como Em revisão.")
        ws["A2"].font = Font(name="Aptos", size=9, italic=True, color=MUTED)
        ws.row_dimensions[2].height = 22
        for col, header in enumerate(HEADERS, 1):
            ws.cell(4, col, header)
        _header(ws, 4, len(HEADERS))
        ws.row_dimensions[4].height = 36
        for idx, item in enumerate(rows, 5):
            values = [item.agency, item.state, item.municipality, item.platform, item.modality,
                      item.bid_number, item.process_number, item.object_text, item.publication_date,
                      item.session_at, item.proposal_deadline, item.product_area, _pertinence(item.status),
                      item.status, item.source, item.source_reference, item.review_note]
            for col, value in enumerate(values, 1):
                cell = ws.cell(idx, col, _safe(value))
                cell.font = Font(name="Aptos", size=9, color=INK)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = Border(bottom=Side(style="hair", color=LINE))
                if idx % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="F6F9FA")
                if col == 9 and value:
                    cell.number_format = "dd/mm/yyyy"
                elif col in (10, 11) and value:
                    cell.number_format = "dd/mm/yyyy hh:mm"
            ws.row_dimensions[idx].height = 42
        for col, width in enumerate([32,8,22,24,24,21,22,58,15,20,20,26,20,25,30,42,48],1):
            ws.column_dimensions[get_column_letter(col)].width = width
        ws.freeze_panes = "A5"
        ws.auto_filter.ref = f"A4:{get_column_letter(len(HEADERS))}{max(4, ws.max_row)}"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.print_title_rows = "1:4"
        ws.sheet_view.zoomScale = 85
        ws.sheet_properties.tabColor = TEAL

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.xlsx")
        wb.save(tmp)
        tmp.replace(path)
        return path


def _previous_month(now):
    return (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)


def ensure_previous_month_archive(force: bool = False):
    now = datetime.now(BR_TZ)
    year, month = _previous_month(now)
    path = monthly_report_path(year, month)
    if path.exists() and not force:
        return path
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(Opportunity).where(_month_condition(year, month))) or 0
    if count or now.day == 1 or force:
        return generate_monthly_report(year, month, force=force)
    return None


def refresh_previous_month_archive_if_exists():
    now = datetime.now(BR_TZ)
    if now.day != 1:
        return None
    try:
        path = ensure_previous_month_archive(force=False)
        if path and path.exists():
            year, month = _previous_month(now)
            return generate_monthly_report(year, month, force=True)
    except Exception:
        logger.exception("Falha ao atualizar relatório mensal anterior")
    return None


def _opportunity_period(item):
    if item.publication_date:
        return item.publication_date.year, item.publication_date.month
    created = item.created_at or datetime.now(BR_TZ)
    if created.tzinfo is None:
        created = created.replace(tzinfo=BR_TZ)
    local_date = created.astimezone(BR_TZ).date()
    return local_date.year, local_date.month


def refresh_monthly_archives_for_opportunities(items):
    periods = {_opportunity_period(item) for item in items}
    for year, month in periods:
        path = monthly_report_path(year, month)
        if not path.exists():
            continue
        try:
            generate_monthly_report(year, month, force=True)
        except Exception:
            logger.exception("Falha ao atualizar relatório mensal %04d-%02d", year, month)


def refresh_monthly_archive_for_opportunity(item):
    refresh_monthly_archives_for_opportunities([item])

def list_monthly_reports():
    root = reports_root()
    if not root.exists():
        return []
    result = []
    pattern = re.compile(r"^(\d{4})-(\d{2})_oportunidades\.xlsx$")
    for path in root.glob("*/*.xlsx"):
        match = pattern.match(path.name)
        if not match:
            continue
        year, month = int(match.group(1)), int(match.group(2))
        if not 1 <= month <= 12:
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime, BR_TZ)
        result.append({"year": year, "month": month, "period": f"{MONTHS[month - 1].capitalize()} de {year}",
                       "filename": path.name, "generated_at": modified.strftime("%d/%m/%Y às %H:%M")})
    return sorted(result, key=lambda item: (item["year"], item["month"]), reverse=True)
