"""Free SEC refresh primitive. Caller owns queue, dedupe and user-facing state."""
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact
from app.services.company_identity_verification import (
    is_foreign_listing,
    name_carries_identity,
    sec_identity_mismatch,
)
from app.services.connectors.sec import SECClient
from app.services.financial_ingestion_service import FinancialIngestionService


def last_sec_refresh(db: Session, company: Company) -> datetime | None:
    doc = db.scalar(select(Document).where(
        Document.company_id == company.id, Document.source_type == "SEC",
        Document.title == f"SEC XBRL facts - {company.ticker.upper()}",
    ))
    raw = (doc.metadata_ or {}).get("last_refreshed_at") if doc else None
    try:
        value = datetime.fromisoformat(raw) if isinstance(raw, str) else None
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value
    except ValueError:
        return None


_US_EXCHANGE_RE = re.compile(
    r"\b(?:NASDAQ(?:GS|GM|CM)?|NEW YORK STOCK EXCHANGE|NYSE(?:ARCA)?|AMEX|ARCA)\b"
)


def sec_eligible(company: Company) -> bool:
    """Identidad SEC verificable: CIK propio o ticker USD en bolsa US.

    Sin esta guarda un ticker europeo pelado (SAN, COV) resolveria en el
    registro US a su gemelo homonimo y contaminaria los fundamentales. La
    usa tanto el refresco por demanda como el backfill programado para no
    encolar jamas una compania que no pueda tener hechos SEC.

    Tercer caso: bolsa literal «UNKNOWN» (alta masiva) con divisa USD y sin
    CIK, la misma evidencia con la que yahoo_symbol trata la ficha como linea
    americana. Aqui solo se ABRE la puerta: refresh_from_sec sigue exigiendo
    que la razon social de la SEC case con la ficha (is_foreign_listing trata
    «UNKNOWN» como bolsa no US), y un homonimo se rechaza y retira. La bolsa
    vacia NO entra: sin bolsa declarada esa comprobacion de nombre no corre.

    En ese tercer caso tampoco entra una ficha cuyo nombre es el propio
    ticker (altas masivas UNKNOWN de prod, 50 de 208: KEY, AHH...): sin razon
    social no hay evidencia de identidad con la que el filtro de nombre pueda
    verificar nada, asi que el camino SEC se cierra (fail closed; sus hechos
    existentes se conservan, ver needs_sec_identity_audit). Con CIK propio la
    identidad ya es explicita y no hace falta el nombre; y una ficha en bolsa
    US declarada resuelve en su propio mercado, sin riesgo de homonimo
    cruzado.
    """
    # Do not send a bare European ticker to the US registry as its US namesake.
    exchange = (company.exchange or "").strip().upper()
    return bool(company.cik) or (
        company.currency == "USD"
        and (
            bool(_US_EXCHANGE_RE.search(exchange))
            or (exchange == "UNKNOWN" and card_name_carries_identity(company))
        )
    )


def has_sec_facts(db: Session, company: Company) -> bool:
    return bool(db.scalar(select(func.count(FinancialFact.id)).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC",
        *tenant_filters(db, FinancialFact),
    )))


def card_name_carries_identity(company: Company) -> bool:
    """La razon social de la ficha aporta evidencia DISTINTA del ticker.

    Con name == ticker (altas masivas sin nombre: 50 de las 208 fichas UNKNOWN
    de prod, 3-dic-2026: KEY, AHH, AIHS...) la comparacion de nombres no puede
    probar que unos hechos son de OTRO emisor, y retirar legitimos es peor que
    no limpiar: la auditoria no toca esas fichas hasta que alguien las nombre.
    """
    return name_carries_identity(
        getattr(company, "name", None), getattr(company, "ticker", None)
    )


def needs_sec_identity_audit(db: Session, company: Company) -> bool:
    """Ficha no elegible para SEC (sin CIK, listado fuera de EE. UU.) que aun
    guarda hechos SEC: pudieron entrar antes de la guarda de homonimos (#4528,
    PRIM/Perimeter) y esa guarda solo corre dentro de refresh_from_sec, a la
    que sec_eligible cierra el paso. Sin esta auditoria nadie los retira."""
    return (
        not company.cik
        and is_foreign_listing(company.exchange)
        and card_name_carries_identity(company)
        and has_sec_facts(db, company)
    )


async def retire_sec_homonym_facts(db: Session, company: Company) -> bool:
    """Retira los hechos SEC de la ficha SOLO si la SEC prueba que son de otro
    emisor (razon social incompatible con la ficha). Fail closed: sin CIK para
    el ticker, error de red, nombre compatible o ficha cuyo nombre es el propio
    ticker (sin evidencia de identidad) no se toca nada."""
    if not card_name_carries_identity(company):
        return False
    ticker = company.ticker.upper()
    try:
        sec = SECClient()
        # El CIK del ticker SEC SIN contraste de identidad: el contraste ES
        # la auditoría (sec_identity_mismatch sobre el entityName de
        # company_facts). Con cik_for_ticker esta vía era código muerto para
        # fichas extranjeras: exige lookup_named, que devuelve None justo
        # cuando la razón social no casa — el caso que hay que limpiar (LRE,
        # simulación #6415 en prod). Decisión: arreglar el lookup (método
        # dedicado cik_of_sec_listing), no eliminar el camino.
        cik = await sec.cik_of_sec_listing(ticker)
        if not cik:
            return False
        facts = await sec.company_facts(cik)
    except Exception:
        return False
    problem = sec_identity_mismatch(
        company_name=company.name,
        exchange=company.exchange,
        sec_entity_name=str(facts.get("entityName") or ""),
    )
    if not problem:
        return False
    FinancialIngestionService()._retire_foreign_sec_data(db, company, ticker, str(cik).zfill(10))
    return True


async def refresh_free_financials(db: Session, company: Company, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    previous = last_sec_refresh(db, company)
    base = {"provider": "SEC", "last_refreshed_at": previous.isoformat() if previous else None, "facts_imported": 0}
    if not sec_eligible(company):
        if needs_sec_identity_audit(db, company) and await retire_sec_homonym_facts(db, company):
            return {**base, "status": "skipped", "reason": "sec_homonimo_retirado"}
        return {**base, "status": "skipped", "reason": "emisor_no_sec"}
    stored = int(db.scalar(select(func.count(FinancialFact.id)).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC",
        *tenant_filters(db, FinancialFact),
    )) or 0)
    if previous and timedelta(0) <= now - previous < timedelta(hours=24) and stored:
        return {**base, "status": "skipped", "reason": "actualizado_ultimas_24h"}
    try:
        result = await FinancialIngestionService().refresh_from_sec(db=db, company=company)
        # Refresh can add zero new facts when the stored history is unchanged.
        count = int(db.scalar(select(func.count(FinancialFact.id)).where(
            FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC",
            *tenant_filters(db, FinancialFact),
        )) or 0)
        if not count:
            return {**base, "status": "error", "reason": "sin_hechos_financieros"}
        timestamp = last_sec_refresh(db, company)
        return {**base, "status": "ok", "last_refreshed_at": timestamp.isoformat() if timestamp else None,
                "facts_imported": int(result.get("facts_imported", 0))}
    except Exception:
        db.rollback()
        # Never return provider exception strings (may contain private URLs).
        return {**base, "status": "error", "reason": "sec_no_disponible"}
