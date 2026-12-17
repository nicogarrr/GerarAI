"""Best-effort evidence bundle assembled at thesis-generate time.

Ley: ninguna tesis sale ``insufficient_data`` si la empresa tiene filings
o precio de mercado que podamos traer. Este servicio intenta, en este
orden y cada fuente con su propio try/except:

  1. Fundamentales SEC EDGAR (companyfacts, sin API key): revenue, shares,
     assets, etc. -> FinancialFacts + Document SEC.
  2. Precio Finnhub (quote) -> MarketPrice; perfil (profile2) -> nombre
     real + market cap.
  3. Filings recientes 10-K/10-Q/8-K (EDGAR submissions) -> Documents SEC.
  4. Noticias materiales ya ingeridas (pipeline news: NewsEvent).
  5. Proximo earnings (calendario NASDAQ existente) + transcripcion
     existente (si no hay, hueco 'pendiente transcripcion').
  6. Investor-relations (IRConnector sobre company.ir_url) -> Documents IR.
  7. Tesis externas: NO se scrapean paywalls; se listan Documents con
     source_type='external_thesis' (via POST /documents/ingest-url o RSS)
     y si no hay, hueco accionable.

Nunca lanza: cada fuente degrada a ``status="pending"`` con el motivo y
un hueco accionable. Nada inventado: solo se persiste lo que devuelve
el proveedor; la ausencia queda marcada como pendiente.

Hermeticidad en tests: la red real pasa por `_await_sync`, que bajo
pytest (``PYTEST_CURRENT_TEST``) falla rapido sin salir a red. Los tests
inyectan datos sustituyendo los metodos `_fetch_*` con mocks, que no
pasan por `_await_sync` y por tanto siguen funcionando. Asi la suite
existente no se vuelve lenta ni flaky por EDGAR/NASDAQ/IR reales.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact, MarketPrice, NewsEvent, Transcript
from app.services.canonical_close import spot_preserves_official_identity
from app.services.company_identity_verification import sec_identity_mismatch, sec_name_related_to_card
from app.services.connectors import earnings_calendar as earnings_calendar_connector
from app.services.connectors import sec_edgar as sec_edgar_connector
from app.services.connectors.finnhub import FinnhubClient
from app.services.connectors.ir import IRConnector
from app.services.date_format import format_date_es
from app.services.fact_deletion import delete_financial_facts
from app.services.number_parsing import parse_machine_decimal as _decimal
from app.services.source_documents import get_or_create_source_document
from app.valuation.currency import ISO_4217_CODES

logger = logging.getLogger(__name__)


def _sec_filing_title(form: str | None, filed: str | None) -> str:
    """Título es-ES de un filing SEC. Sin fecha reconocible se omite la
    cláusula de fecha: nunca «… el None» ni la cadena cruda."""
    label = form or "Documento"
    date_es = format_date_es(filed)
    if date_es:
        return f"{label} presentado ante la SEC el {date_es}"
    return f"{label} presentado ante la SEC"

# Metrica -> (tags us-gaap por preferencia, unidad). Nunca se suman
# tags. Gana el tag con el dato mas reciente: un tag preferido puede
# quedar congelado en el pasado (MSFT dejo de informar "Revenues" tras
# FY2010 y paso a RevenueFromContract...); a igual fecha, manda el orden
# de preferencia (F133).
SEC_EVIDENCE_TAGS: dict[str, tuple[list[str], str]] = {
    # Los dos ultimos son ingresos de arrendador (ASC 842): un REIT puede
    # dejar en RevenueFromContract... solo una partida residual (CPT FY2025:
    # 12,97 M) y etiquetar su ingreso real como OperatingLeaseLeaseIncome
    # (1.573,5 M). Van los ultimos (a igual periodo manda el contractual) y
    # _prefer_lessor_revenue aplica la misma regla que la ingesta completa:
    # en la MISMA presentacion gana el mayor.
    "revenue": (
        ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue", "OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue"],
        "USD",
    ),
    "shares_diluted": (
        ["WeightedAverageNumberOfDilutedSharesOutstanding", "CommonStockSharesOutstanding"],
        "shares",
    ),
    "total_assets": (["Assets"], "USD"),
    "net_income": (["NetIncomeLoss", "ProfitLoss"], "USD"),
    "operating_cash_flow": (["NetCashProvidedByUsedInOperatingActivities"], "USD"),
    "capital_expenditure": (
        ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
        "USD",
    ),
    # Mismos alias que la ingesta completa (SEC_METRIC_MAP). Desde ASU 2016-18
    # muchos emisores solo presentan el tag combinado con caja restringida:
    # POOL dejo de informar CashAndCashEquivalentsAtCarryingValue tras FY2018 y
    # la tesis se quedaba con la caja de 2016-2018 y «falta deuda neta». Va el
    # ultimo: a igual periodo manda la caja sin restringida.
    "cash_and_equivalents": (
        [
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsAndShortTermInvestments",
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        ],
        "USD",
    ),
    # Orden por alcance: el combinado (largo + corto plazo) es la deuda total;
    # LongTermDebtNoncurrent deja fuera la parte corriente (POOL FY2025:
    # 1.186,4 M frente a 1.199,5 M del total) y por eso va el ultimo.
    "total_debt": (
        ["DebtLongtermAndShorttermCombinedAmount", "LongTermDebt", "LongTermDebtNoncurrent"],
        "USD",
    ),
}

# Emisores 20-F/40-F que solo traen ``ifrs-full`` (BN, ASML, BABA...). La
# unidad monetaria se detecta del propio payload; el marcador "USD" solo indica
# que la métrica es monetaria.
SEC_IFRS_EVIDENCE_TAGS: dict[str, tuple[list[str], str]] = {
    "revenue": (["Revenue", "RevenueFromContractsWithCustomers"], "USD"),
    "shares_diluted": (["AdjustedWeightedAverageShares", "NumberOfSharesOutstanding"], "shares"),
    "total_assets": (["Assets"], "USD"),
    "net_income": (["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"], "USD"),
    "operating_cash_flow": (["CashFlowsFromUsedInOperatingActivities"], "USD"),
    "capital_expenditure": (
        [
            "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
            "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
            "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets",
        ],
        "USD",
    ),
    "cash_and_equivalents": (["CashAndCashEquivalents"], "USD"),
    "total_debt": (["Borrowings"], "USD"),
}


def _facts_monetary_currency_status(
    facts: dict[str, Any],
    tags_map: dict[str, tuple[list[str], str]] = SEC_EVIDENCE_TAGS,
    is_annual: Callable[[dict[str, Any], str], bool] | None = None,
    *,
    annual_eligible: Callable[[dict[str, Any], str], bool] | None = None,
    allow_legacy: bool = True,
) -> tuple[str, frozenset[str]]:
    """(estado, códigos): la divisa de los hechos monetarios, sin adivinar.

    Estados: ``"ok"`` (una sola divisa ISO con hechos aprovechables),
    ``"ambiguous"`` (varias: NUNCA se elige una por orden ni se prefiere USD
    en silencio) y ``"absent"`` (ninguna: no es lo mismo que ambigua).

    Elegibilidad unificada con el extractor: primero cuentan las divisas con
    hechos ANUALES aprovechables (form anual y duración anual probada, la
    misma regla de ``_extract_recent_annuals``), porque el extractor importa
    anuales; así un 10-Q trimestral en USD no empata con un 10-K anual en EUR
    ni lo desplaza. Solo si ninguna divisa tiene anuales se mira cualquier
    hecho aprovechable (un emisor con solo trimestrales conserva su divisa).
    Claves de unidad leídas con su grafía original y comparadas en mayúsculas
    («eur» y «EUR» son la misma unidad).
    """
    def eligible(entry: dict[str, Any], metric: str) -> bool:
        if annual_eligible is not None:
            return annual_eligible(entry, metric)
        return str(entry.get("form", "")).upper() in ANNUAL_FORMS and (
            is_annual is None or is_annual(entry, metric)
        )

    def collect(annual_only: bool) -> set[str]:
        codes: set[str] = set()
        for metric, (tags, marker) in tags_map.items():
            if marker != "USD":  # el marcador indica "monetaria"; "shares" no es divisa
                continue
            for tag in tags:
                units = (facts.get(tag) or {}).get("units") or {}
                for key, entries in units.items():
                    code = str(key).strip().upper()
                    if code not in ISO_4217_CODES:
                        continue
                    for entry in entries or []:
                        if not isinstance(entry, dict) or entry.get("val") is None or not entry.get("end"):
                            continue
                        if annual_only and not eligible(entry, metric):
                            continue
                        codes.add(code)
                        break
        return codes

    codes = collect(annual_only=True)
    if not codes and allow_legacy:
        codes = collect(annual_only=False)
    if len(codes) == 1:
        return "ok", frozenset(codes)
    return ("absent", frozenset()) if not codes else ("ambiguous", frozenset(codes))


def _facts_monetary_currency(
    facts: dict[str, Any], tags_map: dict[str, tuple[list[str], str]] = SEC_EVIDENCE_TAGS
) -> str | None:
    """Única divisa ISO 4217 con hechos monetarios aprovechables, o ``None``.

    Sin criterio de duración (no hay ``is_annual``): equivale a la fase
    «cualquier hecho» de ``_facts_monetary_currency_status``. Los importadores
    usan la versión con estado; esta queda para consultas simples.
    """
    status, codes = _facts_monetary_currency_status(facts, tags_map)
    return next(iter(codes)) if status == "ok" else None


def _unit_entries(units: dict[str, Any], unit: str) -> list[Any]:
    """Entradas de ``unit`` leídas con la clave ORIGINAL del payload.

    La SEC no garantiza la grafía de la clave (hay «eur» en minúsculas): la
    comparación es en mayúsculas, pero la lectura usa la clave tal cual viene,
    nunca una reescrita.
    """
    if unit in units:
        return units.get(unit) or []
    wanted = str(unit).strip().upper()
    for key, entries in units.items():
        if str(key).strip().upper() == wanted:
            return entries or []
    return []

ANNUAL_FORMS = {"10-K", "20-F"}
IFRS_40F_FLOWS = frozenset({"revenue", "net_income"})
# Informe anual de cualquier emisor SEC: domestico (10-K), extranjero en
# US GAAP/IFRS (20-F) o canadiense MJDS (40-F, p. ej. BN), con enmiendas.
ANNUAL_REPORT_FILING_FORMS = ("10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A")
# Informe periodico intermedio: 10-Q domestico; los extranjeros publican sus
# resultados trimestrales como 6-K.
INTERIM_FILING_FORMS = ("10-Q", "10-Q/A", "6-K")
FILING_FORMS = (*ANNUAL_REPORT_FILING_FORMS, *INTERIM_FILING_FORMS, "8-K")
# Antes se pedian los 8 filings mas recientes de 10-K/10-Q/8-K: un emisor con
# muchos 8-K (CB, CPT, KKR) llenaba los 8 huecos con 8-K y 10-Q y el 10-K de
# febrero no entraba nunca; un 40-F/6-K (BN) no entraba por formulario. Ahora
# se lee un indice mas largo y el informe anual y el ultimo intermedio tienen
# hueco garantizado (select_filings).
FILING_LOOKUP_LIMIT = 80
MAX_FILING_DOCUMENTS = 8
MAX_IR_DOCUMENTS = 10
MAX_NEWS_ITEMS = 15
EARNINGS_LOOKAHEAD_DAYS = 14
FETCH_TIMEOUT_S = 20.0

EXTERNAL_THESIS_HOWTO = (
    "Las tesis externas se pueden añadir desde Fuentes pegando la URL; "
    "no se scrapean paywalls."
)


def _await_sync(factory, timeout: float = FETCH_TIMEOUT_S):
    """Ejecuta una corrutina desde codigo sincrono con timeout.

    ``factory`` es un callable sin args que crea la corrutina (asi puede
    crearse en el hilo que la ejecuta). Funciona tanto sin event loop
    (caso normal del endpoint sync) como dentro de uno (hilo dedicado).

    Hermeticidad: bajo pytest la red real esta vetada (los tests usan
    mocks de `_fetch_*`, que no pasan por aqui).
    """
    if os.getenv("PYTEST_CURRENT_TEST"):
        raise RuntimeError("hermetic tests: live network disabled (mock _fetch_*)")

    async def _bounded():
        return await asyncio.wait_for(factory(), timeout)

    from app.services.async_bridge import run_from_any_context

    return run_from_any_context(_bounded())


def _log_source_failure(source: str, ticker: str | None, exc: BaseException) -> None:
    """Deja el detalle del fallo de una fuente solo en el log del servidor.

    El ``detail`` de ``_pending`` acaba en el texto de la tesis y en el memo:
    ahí va un mensaje fijo en español, nunca el nombre de la clase de
    excepción ni su texto crudo (que puede traer URLs con token).
    """
    logger.warning(
        "thesis evidence: fuente %s fallo para %s: %s",
        source,
        (ticker or "").upper(),
        redact_secrets(f"{type(exc).__name__}: {exc}")[:500],
    )


def _pending(source: str, detail: str, action: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"status": "pending", "source": source, "detail": detail}
    if action:
        payload["action"] = action
    return payload



def _news_dedupe_key(title: str | None, ticker: str | None) -> str:
    """Clave de la misma noticia en distintas agencias: primeras 10 palabras
    normalizadas del titular, sin el prefijo de ticker."""
    import re as _re
    import unicodedata as _ud

    text = _ud.normalize("NFKD", (title or "").lower())
    text = "".join(ch for ch in text if not _ud.combining(ch))
    words = _re.findall(r"[a-z0-9]+", text)
    if ticker and words and words[0] == ticker.lower():
        words = words[1:]
    return " ".join(words[:10])


def _dedupe_news_rows(rows: list, limit: int, ticker: str | None = None) -> list:
    """Quita duplicados (mismo titular normalizado) conservando el orden y el
    de mayor materialidad; devuelve como mucho `limit` filas."""
    seen: set[str] = set()
    out: list = []
    for row in rows:
        key = _news_dedupe_key(getattr(row, "title", None), ticker)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(row)
        if len(out) >= limit:
            break
    return out

def _existing_document_urls(db: Session, urls: list[str]) -> set[str]:
    """URLs de la lista que YA tienen Document en el tenant: una sola query
    con IN (anti N+1) en vez de una comprobación por candidato."""
    if not urls:
        return set()
    found = db.scalars(
        select(Document.source_url).where(
            Document.source_url.in_(urls),
            *tenant_filters(db, Document),
        )
    ).all()
    # source_url es nullable en el modelo; un IN nunca devuelve NULL, pero el tipo lo exige.
    return {url for url in found if url is not None}


def select_filings(filings: list[dict[str, Any]], limit: int = MAX_FILING_DOCUMENTS) -> list[dict[str, Any]]:
    """Los ``limit`` filings a guardar: el ultimo informe anual y el ultimo
    intermedio siempre, el resto por fecha de presentacion (lo mas reciente).

    ``filings`` llega en el orden del indice de la SEC (mas reciente primero).
    """
    def _form(item: dict[str, Any]) -> str:
        return str(item.get("form") or "").upper()

    chosen: list[dict[str, Any]] = []
    for family in (ANNUAL_REPORT_FILING_FORMS, INTERIM_FILING_FORMS):
        first = next((f for f in filings if _form(f) in family), None)
        if first is not None:
            chosen.append(first)
    for filing in filings:
        if len(chosen) >= limit:
            break
        if not any(filing is c for c in chosen):
            chosen.append(filing)
    order = {id(f): i for i, f in enumerate(filings)}
    return sorted(chosen[:limit], key=lambda f: order.get(id(f), 0))


def annual_report_has_text(db: Session, company_id: int, url: str) -> bool:
    """True si el documento de esa URL ya tiene texto troceado (chunks)."""
    from app.models.entities import DocumentChunk
    from app.services.shared_public_fundamentals import shared_public_filing_has_text

    doc_ids = db.scalars(
        select(Document.id).where(
            Document.company_id == company_id,
            Document.source_url == url,
            *tenant_filters(db, Document),
        )
    ).all()
    if doc_ids and (
        db.scalar(select(DocumentChunk.id).where(DocumentChunk.document_id.in_(doc_ids)).limit(1))
        is not None
    ):
        return True
    return shared_public_filing_has_text(db, company_id, url)


def _filing_published_at(filed: object):
    """Fecha de presentacion (YYYY-MM-DD) como datetime UTC, o None si no es valida."""
    from datetime import datetime

    if isinstance(filed, datetime):
        return filed if filed.tzinfo else filed.replace(tzinfo=UTC)
    try:
        return datetime.strptime(str(filed)[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


class ThesisEvidenceService:
    """Reune y persiste el paquete de evidencia best-effort para una tesis."""

    # -- seansa de red (mockeables en tests) --------------------------------
    def _fetch_cik(self, ticker: str) -> str | None:
        return _await_sync(lambda: sec_edgar_connector.cik_for_ticker(ticker))

    def _fetch_company_facts(self, cik: str) -> dict[str, Any]:
        return _await_sync(lambda: sec_edgar_connector.company_facts(cik))

    def _fetch_filings(self, cik: str) -> list[dict[str, Any]]:
        return _await_sync(
            lambda: sec_edgar_connector.recent_filings(cik, forms=FILING_FORMS, limit=FILING_LOOKUP_LIMIT)
        )

    def _fetch_non_sec_reports(self, company: Company) -> tuple[list[Any], str]:
        from app.services.issuer_reports import discover_reports

        return _await_sync(lambda: discover_reports(company), timeout=60.0)

    def _enqueue_report(self, db: Session, company: Company, link: Any, published: str | None) -> None:
        from app.workers.dramatiq_app import process_document

        kind = "annual_report" if link.kind == "annual" else "interim_report"
        metadata = {"form": kind, "provider": link.source, "report_date_hint": link.date}
        issuer_page_url = getattr(link, "issuer_page_url", None)
        if issuer_page_url:
            metadata["issuer_page_url"] = issuer_page_url
        process_document.send(
            company.ticker, link.title, link.url, kind, published,
            db.info.get("tenant_id"), db.info.get("user_id"),
            filing_metadata=metadata,
        )

    def _non_sec_reports(self, db: Session, company: Company) -> dict[str, Any]:
        """Último informe anual y último periódico de un emisor sin SEC (``issuer_reports``).

        Se encolan con ``process_document`` (texto troceado, citable con su URL
        y fecha); uno ya ingerido no se vuelve a pedir."""
        try:
            links, reason = self._fetch_non_sec_reports(company)
        except Exception as exc:  # noqa: BLE001 - best-effort: la tesis sigue
            _log_source_failure("informes del emisor (sin SEC)", company.ticker, exc)
            return {"status": "pending", "reason": f"{type(exc).__name__}"}
        items: list[dict[str, Any]] = []
        for link in links:
            item = {"kind": link.kind, "url": link.url, "date": link.date, "source": link.source}
            if annual_report_has_text(db, company.id, link.url):
                items.append({**item, "text": "ingested"})
                continue
            published = link.date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", link.date or "") else None
            try:
                self._enqueue_report(db, company, link, published)
            except Exception as exc:  # noqa: BLE001
                _log_source_failure("informes del emisor (sin SEC)", company.ticker, exc)
                items.append({**item, "text": "pending"})
                continue
            items.append({**item, "text": "queued"})
        items.extend(self._uk_subsidiary_reports(db, company))
        return {"status": "ok" if items else "pending", "reason": reason, "items": items}

    def _fetch_uk_group(self, company: Company, hints: list[str], people: list[str] | None = None,
                        db: Session | None = None) -> dict[str, Any] | None:
        from app.services.companies_house_evidence import collect_group_accounts

        tenant = db.info.get("tenant_id") if db is not None else None
        return collect_group_accounts(company.name, hints, people=people or [], db=db, tenant=tenant)

    def _uk_subsidiary_reports(self, db: Session, company: Company) -> list[dict[str, Any]]:
        """Cuentas consolidadas de las filiales britanicas (Companies House) para leerlas enteras.

        Las grandes van en PDF escaneado: la ingesta normal (con OCR) las deja citables por
        pagina, con el nombre de la filial en el titulo para que nadie las tome por las del
        holding. Apagado sin ``COMPANIES_HOUSE_API_KEY``; nunca tumba la tesis."""
        from app.services.companies_house_evidence import (
            holding_people,
            queue_scanned_reads,
            subsidiary_hints,
            subsidiary_reports,
        )

        if not company.name:
            return []
        try:
            hints = subsidiary_hints(db, company, db.info.get("tenant_id"))
            result = self._fetch_uk_group(company, hints, holding_people(db, company), db=db)
            # Las escaneadas (sin iXBRL ni texto) se leen por OCR en el worker: cifras con pagina.
            queue_scanned_reads(result, company.ticker)
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("Companies House (filiales britanicas)", company.ticker, exc)
            return []
        out: list[dict[str, Any]] = []
        for row in subsidiary_reports(result or {}):
            url = str(row["document_url"])
            item = {"kind": "subsidiary_accounts", "url": url, "date": row.get("filed_on"),
                    "source": "Companies House", "company": row.get("company_name"),
                    "company_number": row.get("company_number")}
            if annual_report_has_text(db, company.id, url):
                out.append({**item, "text": "ingested"})
                continue
            try:
                from app.workers.dramatiq_app import process_document

                process_document.send(
                    company.ticker,
                    f"{row.get('company_name')} (filial británica, {row.get('company_number')}) — "
                    f"cuentas «{row.get('accounts_type')}» a {row.get('made_up_to')} (Companies House)",
                    url, "companies_house", row.get("filed_on"), db.info.get("tenant_id"), db.info.get("user_id"),
                    filing_metadata={"form": "subsidiary_accounts", "provider": "Companies House",
                                     "company_number": row.get("company_number"),
                                     "report_date_hint": row.get("made_up_to")},
                )
            except Exception as exc:  # noqa: BLE001
                _log_source_failure("Companies House (filiales britanicas)", company.ticker, exc)
                out.append({**item, "text": "pending"})
                continue
            out.append({**item, "text": "queued"})
        return out

    def _enqueue_annual_report_text(self, db: Session, company: Company, filing: dict[str, Any]) -> None:
        """Encola la descarga + troceado del texto del informe anual (worker).

        No se ingiere en linea: la ingesta confirma su propia transaccion y
        lanza analisis/KPIs, y la tesis corre dentro de la suya. El actor
        existente ``process_document`` hace la descarga con la identidad SEC.
        """
        from app.workers.dramatiq_app import process_document

        process_document.send(
            company.ticker,
            _sec_filing_title(filing.get("form"), filing.get("filing_date")),
            filing.get("document_url"),
            "SEC",
            filing.get("filing_date"),
            db.info.get("tenant_id"),
            db.info.get("user_id"),
            filing_metadata={
                "form": filing.get("form"),
                "accession_number": filing.get("accession_number"),
                "report_date": filing.get("report_date"),
                **({"parent_form": filing["parent_form"]} if filing.get("parent_form") else {}),
            },
        )

    def _fetch_quote(self, ticker: str) -> dict[str, Any]:
        return _await_sync(lambda: FinnhubClient().quote(ticker))

    def _fetch_profile(self, ticker: str) -> dict[str, Any]:
        return _await_sync(lambda: FinnhubClient().profile(ticker))

    def _fetch_earnings(self) -> dict[str, Any]:
        today = date.today()
        return _await_sync(
            lambda: earnings_calendar_connector.fetch_earnings_range(
                today, today + timedelta(days=EARNINGS_LOOKAHEAD_DAYS)
            ),
            timeout=30.0,
        )

    def _fetch_ir(self, ir_url: str, ticker: str):
        return _await_sync(
            lambda: IRConnector().poll(ir_url, ticker=ticker, max_pages=2, max_items=MAX_IR_DOCUMENTS)
        )

    # -- entrada principal ---------------------------------------------------
    def collect(self, db: Session, company: Company) -> dict[str, Any]:
        """Reune evidencia, persiste lo conseguido y devuelve el bundle.

        Nunca lanza: si todo falla, cada bloque queda en pending y la tesis
        sale con el esqueleto honesto actual.
        """
        ticker = company.ticker.upper()
        bundle: dict[str, Any] = {"ticker": ticker, "sources": {}}
        cik: str | None = getattr(company, "cik", None) or None
        # El CIK de la ficha ya probó su identidad al escribirse (guarda de
        # #4528); uno resuelto solo por ticker aún no ha probado nada («AI»
        # en BME es Airtificial; en la SEC «AI» es C3.ai).
        cik_from_card = bool(cik)

        if not cik:
            try:
                cik = self._fetch_cik(ticker)
            except Exception as exc:  # noqa: BLE001 - best-effort
                cik = None
                _log_source_failure("SEC EDGAR ticker map", ticker, exc)
                bundle["sources"]["cik"] = _pending(
                    "SEC EDGAR ticker map", "CIK no resuelto (SEC EDGAR no respondió)."
                )
        if cik:
            bundle["sources"]["cik"] = {"status": "ok", "source": "SEC EDGAR", "cik": cik}

        fundamentals = self._ingest_fundamentals_with_fallback(db, company, cik)
        bundle["sources"]["fundamentals"] = fundamentals
        if fundamentals.get("identity_rejected"):
            # El CIK resuelto por ticker es de OTRO emisor (homónimo): ni la
            # tesis lo cita ni se escribe nada con él (ni hechos ni filings).
            bundle["sources"]["cik"] = _pending(
                "SEC EDGAR ticker map",
                "El CIK resuelto por ticker pertenece a otro emisor; no se usa.",
            )
        # Sin identidad probada (CIK de la ficha, o contraste de razón social
        # superado en _ingest_fundamentals) no entra NADA de la SEC: ni
        # hechos (arriba) ni filings (abajo). Fail closed ante homónimos: el
        # CIK rechazado no llega a filings porque no lleva identity_verified.
        sec_identity_proven = cik_from_card or bool(fundamentals.get("identity_verified"))
        bundle["sources"]["market"] = self._ingest_market(db, company)
        bundle["sources"]["filings"] = self._ingest_filings(
            db, company, cik if sec_identity_proven else None
        )
        bundle["sources"]["news"] = self._collect_news(db, company)
        bundle["sources"]["earnings"] = self._collect_earnings(db, company)
        bundle["sources"]["transcript"] = self._collect_transcript(db, company)
        bundle["sources"]["ir"] = self._ingest_ir(db, company)
        bundle["sources"]["recent_events"] = self._collect_recent_events(
            db, company, bundle["sources"]["ir"]
        )
        bundle["sources"]["external_theses"] = self._collect_external_theses(db, company)
        bundle["sources"].update(self._collect_ownership(db, company))
        db.flush()
        return bundle

    def collect_stored(self, db: Session, company: Company) -> dict[str, Any]:
        """Bloques de evidencia que SOLO leen la base (sin red, sin escritura).

        La generacion de empresas seguidas (stored_evidence_only) no recolecta
        por red, pero noticias, transcripciones y tesis externas ya estan en la
        base: omitirlas dejaba la tesis sin noticias aunque existieran.
        """
        return {
            "ticker": company.ticker.upper(),
            "sources": {
                "news": self._collect_news(db, company),
                "recent_events": self._collect_recent_events(db, company, None),
                "transcript": self._collect_transcript(db, company),
                "external_theses": self._collect_external_theses(db, company),
                **self._collect_ownership(db, company),
            },
        }

    @staticmethod
    def _collect_ownership(db: Session, company: Company) -> dict[str, Any]:
        """Insider (Form 4) y fondos 13F ya persistidos: solo lectura, nunca lanza.

        Conexion 10b: la tesis lee las operaciones insider y el cambio 13F de
        los gestores revisados como dos bloques de evidencia mas.
        """
        from app.services.ticker_ownership_signals import ownership_signals

        signals = ownership_signals(db, company.ticker)
        return {"insider": signals["insider"], "holders": signals["holders"]}

    # -- 1. fundamentales: SEC y, si no aporta, fuentes alternativas ----------
    def _ingest_fundamentals_with_fallback(
        self, db: Session, company: Company, cik: str | None
    ) -> dict[str, Any]:
        """SEC primero; sin CIK o sin us-gaap, el orden de fundamentals_fallback
        (oficial guardado > Yahoo revisado, no oficial)."""
        from app.services.fundamentals_fallback import fill_bridge_gaps, ingest_with_fallback
        from app.services.shared_public_fundamentals import shared_public_facts

        sec_block = self._ingest_fundamentals(db, company, cik)
        block = ingest_with_fallback(db, company, sec_block)
        # El veredicto de identidad SEC lo fija el bloque SEC y vale para todo
        # el bundle (p. ej. filings): debe sobrevivir al fallback de fuentes.
        for key in ("identity_verified", "identity_rejected"):
            if sec_block.get(key):
                block[key] = True
        if block.get("status") != "ok":
            shared_facts = shared_public_facts(db, company.id)
            if shared_facts:
                block = {
                    "status": "ok",
                    "source": "shared_public_fundamentals",
                    "shared": True,
                    "official": any(
                        fact.source_type in {"SEC", "ESEF", "CNMV"} for fact in shared_facts
                    ),
                    "facts_imported": 0,
                    "already_present": len(shared_facts),
                    "metrics": sorted({fact.metric for fact in shared_facts}),
                    "fallback_chain": block.get("fallback_chain", []),
                }
        # Deuda neta / acciones que siguen faltando (ESEF sin deuda mapeada,
        # SEC sin tag de deuda reciente): Yahoo en modo huecos, no oficial.
        block["bridge_gaps"] = fill_bridge_gaps(db, company)
        return block

    def _ingest_fundamentals(
        self, db: Session, company: Company, cik: str | None
    ) -> dict[str, Any]:
        if not cik:
            return _pending(
                "SEC EDGAR companyfacts",
                "Sin CIK no hay companyfacts (empresa no filer USA o EDGAR inaccesible).",
            )
        try:
            facts_payload = self._fetch_company_facts(cik)
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("SEC EDGAR companyfacts", company.ticker, exc)
            return _pending("SEC EDGAR companyfacts", "EDGAR inaccesible ahora mismo.")
        # Identidad del emisor: un ticker reutilizado o un mapa CIK obsoleto no
        # puede pegar los hechos de OTRA empresa a esta tesis. La ingesta
        # completa ya lo comprueba; el atajo de la tesis también debe hacerlo.
        payload_cik = str((facts_payload or {}).get("cik") or "").lstrip("0")
        requested_cik = str(cik or "").lstrip("0")
        company_cik = str(getattr(company, "cik", "") or "").lstrip("0")
        if payload_cik and payload_cik != requested_cik:
            return _pending(
                "SEC EDGAR companyfacts",
                f"El CIK devuelto ({payload_cik}) no es el solicitado ({requested_cik}); no se importan hechos.",
            )
        if company_cik and payload_cik and payload_cik != company_cik:
            return _pending(
                "SEC EDGAR companyfacts",
                f"El CIK devuelto ({payload_cik}) no coincide con el de la ficha ({company_cik}); no se importan hechos.",
            )
        # Mismo ticker, otro emisor: fuera de EE. UU. la razón social del
        # payload tiene que casar con la ficha. MISMA regla que la ingesta
        # completa (refresh_from_sec, #4528: sec_identity_mismatch). Si no
        # casa, no se escribe ni hecho ni documento y el bundle marca el CIK
        # como rechazado para que tampoco entren sus filings.
        sec_name = str((facts_payload or {}).get("entityName") or "")
        identity_problem = sec_identity_mismatch(
            company_name=getattr(company, "name", None),
            exchange=getattr(company, "exchange", None),
            sec_entity_name=sec_name,
        )
        # Con CIK explícito en la ficha (ya contrastado contra el payload
        # justo arriba) la guarda se relaja SOLO para nombres acortados del
        # mismo emisor («BBVA» con su CIK correcto y entityName «Banco Bilbao
        # Vizcaya Argentaria, S.A.»: reserva del auditor 3 sobre #6442). El
        # atajo NO se aplica cuando la razón social de la SEC es
        # completamente distinta (PRM de PRIM -> Perimeter) ni cuando la
        # sigla es ambigua («AI» es token de «C3.ai», «IT» de «Illinois Tool
        # Works»: rechazados por sec_name_related_to_card; un falso aceptado
        # es peor que un falso rechazo). Sin CIK en la ficha (CIK resuelto
        # por ticker, identidad NO probada) no hay atajo: fail closed.
        if identity_problem and company_cik and sec_name_related_to_card(
            sec_name, getattr(company, "name", None)
        ):
            identity_problem = None
        if identity_problem:
            return {
                **_pending(
                    "SEC EDGAR companyfacts",
                    f"{identity_problem}; no se atribuyen sus hechos a esta ficha.",
                ),
                "identity_rejected": True,
            }
        identity_ok: dict[str, Any] = {"identity_verified": True}
        facts = (facts_payload or {}).get("facts") or {}
        us_gaap = facts.get("us-gaap") or {}
        ifrs = facts.get("ifrs-full") or {}
        from app.services.financial_ingestion_service import _has_mapped_sec_facts

        # Same taxonomy choice as full SEC ingestion: incidental US GAAP does
        # not hide IFRS statements, and financial US GAAP is never mixed with IFRS.
        if us_gaap and (not ifrs or _has_mapped_sec_facts(us_gaap)):
            # La divisa de reporte se detecta del propio payload tambien en
            # us-gaap: un emisor extranjero puede presentar en US GAAP pero
            # reportar en EUR/GBP, y buscar solo la unidad "USD" dejaba la
            # evidencia vacia. Solo una divisa unica con hechos aprovechables
            # manda; sin deteccion o con ambiguedad, el contrato USD no cambia.
            status, codes = _facts_monetary_currency_status(us_gaap, annual_eligible=self._is_annual_fact)
            if status == "ambiguous":
                return {
                    **identity_ok,
                    **_pending(
                        "SEC EDGAR companyfacts",
                        "Hechos monetarios en más de una divisa ("
                        + ", ".join(sorted(codes))
                        + ") sin señal de cuál manda; no se importa ninguna para no elegir en silencio.",
                    ),
                }
            extracted = self._extract_recent_annuals(
                us_gaap, currency=next(iter(codes)) if status == "ok" else "USD"
            )
            taxonomy = "us-gaap"
        else:
            # IFRS already used to be eligible if there was no US GAAP at all.
            # The newly reachable branch only admits the verified 40-F flows;
            # no legacy fallback for shares, CapEx or partial-period facts there.
            switched_from_incidental = bool(us_gaap)
            tags_map = (
                {metric: tags for metric, tags in SEC_IFRS_EVIDENCE_TAGS.items() if metric in IFRS_40F_FLOWS}
                if switched_from_incidental else SEC_IFRS_EVIDENCE_TAGS
            )
            # Capture the same effective date for currency selection and extraction.
            eligible = partial(
                self._is_annual_fact, ifrs_40f_cutoff=local_today() if ifrs else None,
                ifrs_40f_only=switched_from_incidental,
            )
            if ifrs:
                status, codes = _facts_monetary_currency_status(
                    ifrs, tags_map, annual_eligible=eligible, allow_legacy=not switched_from_incidental
                )
                if status == "ambiguous":
                    return {
                        **identity_ok,
                        **_pending(
                            "SEC EDGAR companyfacts",
                            "Hechos monetarios en más de una divisa ("
                            + ", ".join(sorted(codes))
                            + ") sin señal de cuál manda; no se importa ninguna para no elegir en silencio.",
                        ),
                    }
                if switched_from_incidental and status != "ok":
                    return {
                        **identity_ok,
                        **_pending("SEC EDGAR companyfacts", "Sin flujos anuales 40-F IFRS aprovechables."),
                    }
                currency = next(iter(codes)) if status == "ok" else "USD"
            else:
                currency = "USD"
            extracted = self._extract_recent_annuals(
                ifrs, tags_map=tags_map, currency=currency, annual_eligible=eligible,
                allow_legacy=not switched_from_incidental,
            )
            taxonomy = "ifrs-full"
        if not extracted:
            return {
                **identity_ok,
                **_pending(
                    "SEC EDGAR companyfacts",
                    f"CIK {cik} sin métricas {taxonomy} aprovechables.",
                ),
            }
        document = self._get_or_create_document(
            db,
            company,
            title=f"SEC XBRL companyfacts - {company.ticker.upper()}",
            source_type="SEC",
            source_url=(
                f"https://data.sec.gov/api/xbrl/companyfacts/CIK{str(cik).zfill(10)}.json"
            ),
        )
        # Aditivo, nunca destructivo: refresh/sec es el duenio del historico
        # SEC completo; aqui solo rellenamos el ultimo anual si falta. Antes
        # este paso borraba TODOS los facts SEC y dejaba 1 ano por metrica,
        # tirando abajo el DCF (insufficient_data) tras cada tesis.
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        existing = {
            (fact.metric, fact.period)
            for fact in db.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id == company.id,
                    FinancialFact.source_type == "SEC",
                    tenant_filter,
                )
            )
        }
        imported = 0
        skipped_existing = 0
        for metric, infos in extracted.items():
            for info in infos:
                if (metric, info["period"]) in existing:
                    skipped_existing += 1
                    continue
                value = _decimal(info["value"])
                if value is None:
                    continue
                if metric == "capital_expenditure":
                    # PaymentsToAcquire... llega en positivo; el resto de la
                    # app guarda el capex en negativo (salida de caja), como la
                    # ingesta SEC completa. En positivo, FCF = OCF + capex salia
                    # inflado en 2 x capex (TTM, modelo a largo plazo).
                    value = -abs(value)
                filed_raw = str(info.get("filed") or "")[:10]
                try:
                    filed = date.fromisoformat(filed_raw) if filed_raw else None
                except ValueError:
                    filed = None
                db.add(
                    FinancialFact(
                        company_id=company.id,
                        metric=metric,
                        value=value,
                        unit=info["unit"],
                        period=info["period"],
                        fiscal_year=info["fiscal_year"],
                        fiscal_quarter=info.get("fiscal_quarter"),
                        source_id=document.id,
                        source_type="SEC",
                        is_reported=True,
                        confidence=Decimal("0.95"),
                        filed=filed,
                        accession_number=str(info.get("accn") or "")[:40] or None,
                    )
                )
                imported += 1
        db.flush()
        if imported == 0 and skipped_existing == 0:
            return {
                **identity_ok,
                **_pending("SEC EDGAR companyfacts", "Hechos sin valor numerico aprovechable."),
            }
        return {
            **identity_ok,
            "status": "ok",
            "source": "SEC EDGAR companyfacts",
            "facts_imported": imported,
            "already_present": skipped_existing,
            "metrics": sorted(extracted.keys()),
            "document_id": document.id,
        }

    # Metricas de flujo (duracion): un hecho sin ``start`` no puede
    # probar que cubre un ano, asi que no entra al pool anual. Las
    # instantaneas (balance, acciones) no llevan ``start`` por naturaleza.
    FLOW_METRICS = frozenset({"revenue", "net_income", "operating_cash_flow"})

    @classmethod
    def _is_annual_duration(cls, entry: dict[str, Any], metric: str) -> bool:
        """True si el hecho prueba duracion ~1 ano (flujos) o es
        instantaneo sin ``start``.

        Los 10-K republican trimestres: un form anual NO garantiza
        duracion anual (MSFT FY2010: revenue 16.039B con start 2010-04-01
        es el Q4, no el ano - F133). Fechas no parseables: cerrado.
        """
        start, end = entry.get("start"), entry.get("end")
        if not start:
            return metric not in cls.FLOW_METRICS
        try:
            days = (
                datetime.strptime(str(end), "%Y-%m-%d").date()
                - datetime.strptime(str(start), "%Y-%m-%d").date()
            ).days
        except (TypeError, ValueError):
            return False
        return 300 <= days <= 400

    @classmethod
    def _is_annual_fact(
        cls, entry: dict[str, Any], metric: str, *, ifrs_40f_cutoff: date | None = None,
        ifrs_40f_only: bool = False,
    ) -> bool:
        form = str(entry.get("form", "")).upper()
        if form in ANNUAL_FORMS and not ifrs_40f_only:
            return cls._is_annual_duration(entry, metric)
        if not (form == "40-F" and ifrs_40f_cutoff is not None and metric in IFRS_40F_FLOWS):
            return False
        # Newly eligible 40-F facts retain their own filing evidence, not a
        # timestamp from the ingest or the generic document's metadata.
        if not cls._is_annual_duration(entry, metric):
            return False
        if not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", str(entry.get("accn", ""))):
            return False
        try:
            return date.fromisoformat(entry["end"]) <= date.fromisoformat(entry["filed"]) <= ifrs_40f_cutoff
        except (KeyError, TypeError, ValueError):
            return False

    # Serie anual reciente por metrica (por defecto 3 ejercicios): el modelo
    # a largo plazo necesita historial (p. ej. dos periodos de ingresos) y la
    # SEC lo publica aunque el ultimo 10-K ya no traiga la linea (HYMC: la
    # linea de ingresos desaparece tras FY2023, pero FY2022 sigue en
    # companyfacts). Aditivo: cada (metrica, periodo) se inserta una sola vez.
    # Ingresos por arrendamiento (ASC 842). Espejo de
    # financial_ingestion_service.LESSOR_REVENUE_CONCEPTS (misma regla: no se
    # suman, pueden solaparse; en la misma presentacion gana el mayor).
    LESSOR_REVENUE_TAGS = (
        "OperatingLeaseLeaseIncome",
        "OperatingLeasesIncomeStatementLeaseRevenue",
    )

    def _prefer_lessor_revenue(
        self,
        us_gaap: dict[str, Any],
        tags: list[str],
        unit: str,
        by_end: dict[str, tuple[int, str, str, dict[str, Any]]],
    ) -> dict[str, tuple[int, str, str, dict[str, Any]]]:
        """Arrendador vs contractual en la MISMA presentacion: gana el mayor.

        Caso real (CPT FY2025, medido por el Piloto en prod): la tesis marcaba
        «respaldada / 1 prueba: ingresos 12,97 MUSD» (RevenueFromContract...
        residual) mientras finanzas mostraba 1.573,5 MUSD
        (OperatingLeaseLeaseIncome) del MISMO 10-K. La preferencia de tag por
        si sola coronaba la partida residual. Regla de la ingesta completa
        (_revenue_with_lessor_income): mismo periodo y mismo accn, max.
        Presentaciones distintas (accn distinto) no se mezclan.
        """
        best: dict[tuple[str, Any], tuple[int, str, str, dict[str, Any]]] = {}
        for preference, tag in enumerate(tags):
            if tag not in self.LESSOR_REVENUE_TAGS:
                continue
            entries = ((us_gaap.get(tag) or {}).get("units") or {}).get(unit, [])
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("val") is None or not entry.get("end"):
                    continue
                if not self._is_annual_fact(entry, "revenue"):
                    continue
                key = (str(entry["end"]), entry.get("accn"))
                current = best.get(key)
                if current is None or entry["val"] > current[3]["val"]:
                    best[key] = (preference, str(entry.get("filed", "")), tag, entry)
        for end, chosen in list(by_end.items()):
            if chosen[2] in self.LESSOR_REVENUE_TAGS:
                continue  # ya es arrendador: no habia contractual en su periodo
            candidate = best.get((end, chosen[3].get("accn")))
            if candidate is not None and candidate[3]["val"] > chosen[3]["val"]:
                by_end[end] = candidate
        return by_end

    RECENT_ANNUAL_YEARS = 3

    def _extract_recent_annuals(
        self,
        us_gaap: dict[str, Any],
        max_years: int | None = None,
        *,
        tags_map: dict[str, tuple[list[str], str]] | None = None,
        currency: str | None = None,
        annual_eligible: Callable[[dict[str, Any], str], bool] | None = None,
        allow_legacy: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        """Hasta ``max_years`` hechos ANUALES por metrica, del mas reciente al mas antiguo.

        ``tags_map``/``currency`` permiten leer ``ifrs-full`` con la divisa de
        reporte del propio payload. Sin ellos se mantiene el contrato us-gaap.
        """
        limit = max_years or self.RECENT_ANNUAL_YEARS
        mapping = tags_map or SEC_EVIDENCE_TAGS
        eligible = annual_eligible or self._is_annual_fact
        out: dict[str, list[dict[str, Any]]] = {}
        for metric, (tags, unit) in mapping.items():
            if unit == "USD" and currency:
                unit = currency
            # periodo (end) -> (preferencia de tag, filed, entry): a igual
            # periodo manda el tag preferido; a mismo tag, el envio reciente.
            by_end: dict[str, tuple[int, str, str, dict[str, Any]]] = {}
            for preference, tag in enumerate(tags):
                entries = _unit_entries((us_gaap.get(tag) or {}).get("units") or {}, unit)
                for entry in entries:
                    if not isinstance(entry, dict) or entry.get("val") is None or not entry.get("end"):
                        continue
                    if not eligible(entry, metric):
                        continue
                    end = str(entry["end"])
                    filed = str(entry.get("filed", ""))
                    current = by_end.get(end)
                    if current is None or preference < current[0] or (
                        preference == current[0] and filed > current[1]
                    ):
                        by_end[end] = (preference, filed, tag, entry)
            if metric == "revenue" and by_end:
                by_end = self._prefer_lessor_revenue(us_gaap, tags, unit, by_end)
            if not by_end:
                if not allow_legacy:
                    continue
                legacy_map = self._extract_latest_annual(
                    us_gaap, tags_map=mapping, currency=currency, annual_eligible=eligible
                )
                legacy = legacy_map.get(metric)
                if legacy is not None:
                    out[metric] = [legacy]
                continue
            infos: list[dict[str, Any]] = []
            for end in sorted(by_end.keys(), reverse=True)[:limit]:
                _, _, tag, entry = by_end[end]
                try:
                    fiscal_year = int(end[:4])
                except ValueError:
                    fiscal_year = None
                infos.append(
                    {
                        "value": entry["val"],
                        "unit": unit,
                        "period": f"{end}:FY",
                        "fiscal_year": fiscal_year,
                        "fiscal_quarter": "FY",
                        "concept": tag,
                        "form": entry.get("form"),
                        "filed": entry.get("filed"),
                        "accn": entry.get("accn"),
                    }
                )
            out[metric] = infos
        return out

    def _extract_latest_annual(
        self,
        us_gaap: dict[str, Any],
        *,
        tags_map: dict[str, tuple[list[str], str]] | None = None,
        currency: str | None = None,
        annual_eligible: Callable[[dict[str, Any], str], bool] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Ultimo hecho anual por metrica (fallback: ultimo trimestre).

        Reglas (F133, MSFT tenant 5):
        - la duracion del hecho, no solo el form: un trimestre republicado
          en un 10-K no es un dato anual, y las metricas de flujo sin
          ``start`` tampoco (no pueden probar duracion);
        - el fallback nunca etiqueta FY lo que no probo duracion anual;
        - entre tags gana el hecho ANUAL sobre cualquier trimestre, y
          dentro de la misma clase el de periodo cubierto mas reciente
          (end), no el de envio mas reciente (filed): una enmienda de un
          periodo antiguo no desplaza al periodo nuevo. A doble empate
          manda la preferencia declarada en SEC_EVIDENCE_TAGS; nunca se
          suman tags.
        """
        out: dict[str, dict[str, Any]] = {}
        mapping = tags_map or SEC_EVIDENCE_TAGS
        eligible = annual_eligible or self._is_annual_fact
        for metric, (tags, unit) in mapping.items():
            if unit == "USD" and currency:
                unit = currency
            best: dict[str, Any] | None = None
            for tag in tags:
                entries = _unit_entries((us_gaap.get(tag) or {}).get("units") or {}, unit)
                valid = [
                    e
                    for e in entries
                    if isinstance(e, dict) and e.get("val") is not None and e.get("end")
                ]
                annual = [e for e in valid if eligible(e, metric)]
                pool = annual or valid
                if not pool:
                    continue
                # Periodo cubierto primero: una enmienda (filed reciente de
                # un end antiguo) no desplaza al periodo nuevo.
                pool.sort(key=lambda e: (str(e.get("end", "")), str(e.get("filed", ""))))
                latest = pool[-1]
                end = str(latest["end"])
                try:
                    fiscal_year = int(end[:4])
                except ValueError:
                    fiscal_year = None
                is_annual = eligible(latest, metric)
                candidate = {
                    "value": latest["val"],
                    "unit": unit,
                    "period": f"{end}:FY" if is_annual else f"{end}:{latest.get('form')}",
                    "fiscal_year": fiscal_year,
                    "fiscal_quarter": "FY" if is_annual else None,
                    "concept": tag,
                    "form": latest.get("form"),
                }
                # Anual > trimestre entre tags; dentro de la clase, el
                # periodo cubierto mas reciente; doble empate -> el tag ya
                # elegido (preferencia declarada).
                key = (is_annual, end, str(latest.get("filed", "")))
                if best is None or key > best["_key"]:
                    candidate["_key"] = key
                    best = candidate
            if best is not None:
                best.pop("_key", None)
                out[metric] = best
        return out

    # -- 2. precio + perfil Finnhub -------------------------------------------
    def _ingest_market(self, db: Session, company: Company) -> dict[str, Any]:
        ticker = company.ticker.upper()
        result: dict[str, Any] = {"status": "pending", "source": "Finnhub"}
        # Finnhub resuelve el ticker PELADO en bolsas de EE. UU.: para un emisor
        # no-US devuelve otro emisor o su ADR. Sin este guard el precio USD del
        # ADR se guardaba bajo la identidad/divisa del listado local.
        from app.services.market_refresh_service import _us_listed

        us_listed = _us_listed(company)
        quote = None
        if not us_listed:
            result["detail"] = (
                "Cotización Finnhub omitida: el ticker sin sufijo resolvería al "
                "listado de EE. UU.; el precio local lo aporta la fuente de mercado."
            )
        else:
            try:
                quote = self._fetch_quote(ticker)
            except Exception as exc:  # noqa: BLE001 - best-effort
                _log_source_failure("Finnhub quote", ticker, exc)
                result["detail"] = "Cotización inaccesible ahora mismo."
                quote = None
        price = _decimal((quote or {}).get("c")) if quote else None
        # Fallar cerrado ante payload malformado: timestamp o volumen invalidos
        # no propagan una excepcion; sin fecha honesta no se escribe barra.
        try:
            timestamp = int((quote or {}).get("t") or 0) if quote else 0
            quote_date = datetime.fromtimestamp(timestamp, tz=UTC).date() if timestamp > 0 else None
        except (TypeError, ValueError, OverflowError, OSError):
            quote_date = None
        try:
            volume = int(quote["v"]) if quote and quote.get("v") is not None else None
        except (TypeError, ValueError):
            volume = None
        if price is not None and price > 0:
            if quote_date is None:
                # Sin timestamp del proveedor no hay fecha honesta: fechar la
                # quote con el dia de la ingesta fabricaba barras de fin de
                # semana con el ultimo cierre conocido.
                result["detail"] = "Quote sin timestamp valido del proveedor: no se escribe barra sin fecha honesta."
            elif quote_date > datetime.now(UTC).date():
                result["detail"] = "Quote con fecha futura rechazada."
            else:
                existing = db.scalar(
                    select(MarketPrice).where(
                        MarketPrice.company_id == company.id, MarketPrice.date == quote_date
                    )
                )
                if existing and existing.quote_currency not in (None, "USD"):
                    result.update({"status": "unknown_price_unit", "detail": "Quote sin unidad verificable para esta barra ajustada."})
                elif existing:
                    # Barra real ya persistida: se actualiza solo el close y se
                    # preservan OHLC y el adjusted autentico de esa fecha.
                    existing.close = price
                    if volume is not None:
                        existing.volume = volume
                    # Barra oficial canonica: conserva fuente y unidad; solo
                    # se refresca el close (ver canonical_close).
                    if not spot_preserves_official_identity(existing.source):
                        existing.source = "Finnhub"
                        existing.quote_currency = "USD"
                else:
                    # Spot no es barra ajustada: adj_close NULL, nunca una copia
                    # de close que afirme un ajuste no realizado.
                    db.add(
                        MarketPrice(
                            company_id=company.id,
                            date=quote_date,
                            open=price,
                            high=price,
                            low=price,
                            close=price,
                            adj_close=None,
                            volume=volume,
                            source="Finnhub",
                            quote_currency="USD",
                        )
                    )
                if result["status"] != "unknown_price_unit":
                    result.update({"status": "ok", "price": float(price), "price_as_of": quote_date.isoformat()})
        else:
            result["detail"] = result.get("detail") or "Quote sin precio util (c<=0 o vacio)."
        try:
            profile = self._fetch_profile(ticker)
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("Finnhub profile", ticker, exc)
            result["profile_detail"] = "Perfil inaccesible ahora mismo."
            profile = None
        if profile:
            name = str(profile.get("name") or "").strip()
            if name and (not (company.name or "").strip() or company.name.strip().upper() == ticker):
                company.name = name
                db.add(company)
                result["name"] = name
            market_cap = _decimal(profile.get("marketCapitalization"))
            # El market cap del perfil viene en la divisa que declara el
            # proveedor. Guardarlo siempre como USD convertía un market cap en
            # EUR/GBP/JPY en una cifra 1:1 falsa. Si la divisa no casa con la
            # del maestro y no es un listado US, no se escribe.
            cap_currency = str(profile.get("currency") or company.currency or "USD").upper()
            company_currency = str(company.currency or "").upper()
            if not us_listed and company_currency and cap_currency != company_currency:
                cap_currency = ""
            # El market cap se fecha con la sesion de la quote del proveedor,
            # nunca con el dia de la ingesta (fabricaba hechos de sabado/domingo
            # con una variacion inexistente). Sin fecha honesta no se escribe.
            cap_date = quote_date if quote_date and quote_date <= datetime.now(UTC).date() else None
            if market_cap is not None and market_cap > 0 and cap_date is not None and cap_currency:
                # marketCapitalization de Finnhub viene en millones de la
                # divisa del perfil.
                value = market_cap * Decimal("1000000")
                period = cap_date.isoformat()
                already = db.scalar(
                    select(FinancialFact).where(
                        FinancialFact.company_id == company.id,
                        FinancialFact.metric == "market_cap",
                        FinancialFact.period == period,
                        FinancialFact.source_type == "Finnhub",
                    )
                )
                if already is None:
                    db.add(
                        FinancialFact(
                            company_id=company.id,
                            metric="market_cap",
                            value=value,
                            unit=cap_currency,
                            period=period,
                            source_id=None,
                            source_type="Finnhub",
                            is_reported=True,
                            confidence=Decimal("0.75"),
                        )
                    )
                result["market_cap"] = float(value)
            exchange = str(profile.get("exchange") or "").strip()
            if exchange and not (company.exchange or "").strip():
                company.exchange = exchange
                db.add(company)
        db.flush()
        if result["status"] != "ok" and "market_cap" not in result and "name" not in result:
            result.setdefault("detail", "Sin precio ni perfil (sin FINNHUB_API_KEY o red).")
        return result

    def _shared_sec_filings(self, db: Session, company: Company) -> dict[str, Any] | None:
        from app.services.shared_public_fundamentals import shared_public_sec_documents

        docs = shared_public_sec_documents(db, company.id, limit=MAX_FILING_DOCUMENTS)
        if not docs:
            return None
        items = [
            {
                "form": (doc.metadata_ or {}).get("form"),
                "filing_date": (doc.metadata_ or {}).get("filing_date"),
                "url": doc.source_url,
            }
            for doc in docs
        ]
        return {
            "status": "ok",
            "source": "SEC EDGAR submissions (shared)",
            "shared": True,
            "items": items,
            "documents_created": 0,
        }

    # -- 3. filings como documentos -------------------------------------------
    def _ingest_filings(
        self, db: Session, company: Company, cik: str | None
    ) -> dict[str, Any]:
        if not cik:
            shared = self._shared_sec_filings(db, company)
            if shared is not None:
                return shared
            pending = _pending("SEC EDGAR submissions", "Sin CIK no hay filings.")
            # Emisor sin SEC (Canadá, Reino Unido…): sus informes del registro
            # oficial del mercado o de su web, por la ingesta normal de documentos.
            return {**pending, "non_sec_reports": self._non_sec_reports(db, company)}
        try:
            filings = self._fetch_filings(cik) or []
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("SEC EDGAR submissions", company.ticker, exc)
            shared = self._shared_sec_filings(db, company)
            if shared is not None:
                return shared
            return _pending("SEC EDGAR submissions", "Filings de SEC EDGAR inaccesibles ahora mismo.")
        created = 0
        items: list[dict[str, Any]] = []
        filings = select_filings(filings)
        candidate_urls = [f.get("document_url") or f.get("index_url") for f in filings]
        # Las URLs añadidas en este mismo bucle cuentan como existentes para
        # los siguientes (mismo criterio que el autoflush del chequeo antiguo).
        known_urls = _existing_document_urls(db, [u for u in candidate_urls if u])
        for filing in filings:
            form = filing.get("form")
            url = filing.get("document_url") or filing.get("index_url")
            filed = filing.get("filing_date")
            items.append({"form": form, "filing_date": filed, "url": url})
            if not url or url in known_urls:
                continue
            known_urls.add(url)
            db.add(
                Document(
                    company_id=company.id,
                    title=_sec_filing_title(form, filed),
                    source_type="SEC",
                    source_url=url,
                    # Sin published_at la UI de Fuentes (orden por fecha de
                    # publicacion) mandaba los filings nuevos al final.
                    published_at=_filing_published_at(filed),
                    metadata_={
                        "form": form,
                        "filing_date": filed,
                        "accession_number": filing.get("accession_number"),
                        "provider": "SEC EDGAR submissions",
                    },
                )
            )
            created += 1
        db.flush()
        if not items:
            shared = self._shared_sec_filings(db, company)
            if shared is not None:
                return shared
            return _pending("SEC EDGAR submissions", "Sin informe anual, trimestral ni 8-K recientes.")
        return {
            "status": "ok",
            "source": "SEC EDGAR submissions",
            "items": items,
            "documents_created": created,
            "annual_report": self._annual_report_text(db, company, filings),
        }

    def _annual_report_text(
        self, db: Session, company: Company, filings: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Estado del TEXTO del ultimo informe anual; si falta, se encola.

        Los filings de arriba se guardan como ficha (URL + fecha, sin texto).
        Los motores sectoriales necesitan el texto del informe anual (ratio
        combinado, NOI, segmentos), asi que se pide su ingesta completa.
        """
        annual = next(
            (f for f in filings if str(f.get("form") or "").upper() in ANNUAL_REPORT_FILING_FORMS),
            None,
        )
        if annual is None or not annual.get("document_url"):
            return _pending("SEC EDGAR (informe anual)", "No hay informe anual (10-K/20-F/40-F) en el indice de la SEC.")
        url = annual["document_url"]
        base = {"form": annual.get("form"), "filing_date": annual.get("filing_date"), "url": url}
        # 40-F / 10-K con EX-13: el informe anual de verdad va en un anexo.
        exhibits = self._annual_report_exhibits(db, company, annual)
        if exhibits:
            base["exhibits"] = exhibits
        if annual_report_has_text(db, company.id, url):
            return {"status": "ok", "source": "SEC EDGAR (informe anual)", "text": "ingested", **base}
        try:
            self._enqueue_annual_report_text(db, company, annual)
        except Exception as exc:  # noqa: BLE001 - best-effort: la tesis sigue
            _log_source_failure("SEC EDGAR (informe anual)", company.ticker, exc)
            return _pending("SEC EDGAR (informe anual)", "No se pudo encolar la descarga del informe anual.")
        return {"status": "queued", "source": "SEC EDGAR (informe anual)", "text": "queued", **base}

    def _fetch_annual_report_exhibits(self, filing: dict[str, Any]) -> list[dict[str, Any]]:
        from app.services.annual_report_exhibits import fetch_report_exhibits

        return _await_sync(lambda: fetch_report_exhibits(filing))

    def _annual_report_exhibits(
        self, db: Session, company: Company, annual: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Anexos del informe anual (EX-99.x de un 40-F, EX-13 de un 10-K): su
        texto se encola igual que el del documento principal, con su tipo y
        el filing del que cuelgan, para que la tesis y el desglose por partes
        lean el MD&A y los segmentos y los citen con su URL."""
        from app.services.annual_report_exhibits import ANNUAL_WITH_EXHIBIT_REPORT

        form = str(annual.get("form") or "").upper()
        if form not in ANNUAL_WITH_EXHIBIT_REPORT:
            return []
        try:
            exhibits = self._fetch_annual_report_exhibits(annual) or []
        except Exception as exc:  # noqa: BLE001 - best-effort: la tesis sigue
            _log_source_failure("SEC EDGAR (anexos del informe anual)", company.ticker, exc)
            return []
        out: list[dict[str, Any]] = []
        for ex in exhibits:
            item = {"type": ex.get("type"), "url": ex.get("url"), "size": ex.get("size")}
            if annual_report_has_text(db, company.id, str(ex.get("url") or "")):
                out.append({**item, "text": "ingested"})
                continue
            exhibit_filing = {
                **annual,
                "form": f"{form} {ex.get('type')}",
                "document_url": ex.get("url"),
                "parent_form": form,
            }
            try:
                self._enqueue_annual_report_text(db, company, exhibit_filing)
            except Exception as exc:  # noqa: BLE001
                _log_source_failure("SEC EDGAR (anexos del informe anual)", company.ticker, exc)
                out.append({**item, "text": "pending"})
                continue
            out.append({**item, "text": "queued"})
        return out

    # -- 4. noticias (solo lectura del pipeline news) --------------------------
    def _collect_news(self, db: Session, company: Company) -> dict[str, Any]:
        # Antes: las 40 de mayor «materialidad» de todo el histórico, y de ahí
        # 5. Medido en prod (ASTS, 3-nov-2026): la materialidad da 10 a
        # titulares de opinión y la tesis se quedó con noticias del 8 al 20 de
        # octubre, sin Brasil (26-oct), el handoff (2-nov) ni Chile (3-nov),
        # que ya estaban en el pipeline. Ahora manda la fecha: las de los
        # últimos días, agrupadas por historia, con hueco para comunicados y
        # 8-K (recent_material_events). Sin nada en la ventana se vuelve al
        # criterio anterior para no dejar la sección vacía.
        # Una misma noticia publicada por varias agencias cuenta una vez.
        # Captacion de demandantes de despachos de abogados y paginas de datos
        # de precios no son noticias de la empresa: no entran en la tesis.
        from app.services.recent_material_events import WINDOW_DAYS, pick_recent_news_rows
        from app.services.ticker_news_lane import is_data_page_headline, is_law_firm_solicitation

        now = datetime.now(UTC)
        recent = db.scalars(
            select(NewsEvent)
            .where(
                NewsEvent.company_id == company.id,
                NewsEvent.date >= now - timedelta(days=WINDOW_DAYS),
            )
            .order_by(desc(NewsEvent.date))
            .limit(400)
        ).all()
        rows = pick_recent_news_rows(
            list(recent), now=now, ticker=company.ticker, company_name=company.name, limit=MAX_NEWS_ITEMS
        )
        if not rows:
            candidates = [
                row
                for row in db.scalars(
                    select(NewsEvent)
                    .where(NewsEvent.company_id == company.id)
                    .order_by(desc(NewsEvent.materiality_score), desc(NewsEvent.date))
                    .limit(MAX_NEWS_ITEMS * 8)
                ).all()
                if not (
                    is_law_firm_solicitation(
                        (row.metadata_ or {}).get("source_headline") or row.title, None
                    )
                    or is_data_page_headline((row.metadata_ or {}).get("source_headline") or row.title)
                )
            ]
            rows = _dedupe_news_rows(
                candidates,
                MAX_NEWS_ITEMS,
                company.ticker,
            )
        if not rows:
            return _pending(
                "news pipeline (NewsEvent)",
                "Sin noticias ingeridas para este ticker.",
            )
        return {
            "status": "ok",
            "source": "news pipeline (NewsEvent)",
            "items": [
                {
                    "id": r.id,
                    "title": r.title,
                    "date": r.date.isoformat() if r.date else None,
                    "source": r.source,
                    "materiality": r.materiality_score,
                    "url": r.url,
                    # Titular original publicado por el medio (si el conector lo
                    # guardo): es lo unico citable verbatim. `title` es un
                    # resumen compuesto por la app y NUNCA se presenta como
                    # titular publicado.
                    "source_headline": (r.metadata_ or {}).get("source_headline"),
                    "date_source": (r.metadata_ or {}).get("date_source"),
                    # Marca persistida en ingesta: la narrativa la usa para
                    # preguntar si hay version mas reciente del hecho.
                    "requires_update": bool(r.requires_update),
                }
                for r in rows
            ],
        }

    # -- 4b. hechos recientes (SEC 8-K/6-K, comunicados, IR, noticias) ---------
    def _collect_recent_events(
        self, db: Session, company: Company, ir_status: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Hechos materiales de los últimos días con fecha y fuente. Solo lee
        la base: en ``collect`` va después de ingerir filings e IR, así que
        incluye lo recién traído. Un fallo no rompe la tesis."""
        from app.services.recent_material_events import collect_recent_events

        try:
            return collect_recent_events(db, company, ir_status=ir_status)
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("hechos recientes", company.ticker, exc)
            return _pending("hechos recientes", "No se pudieron leer los hechos recientes.")

    # -- 5a. proximo earnings ---------------------------------------------------
    def _collect_earnings(self, db: Session, company: Company) -> dict[str, Any]:
        del db  # solo red + traza; no escribe en este bloque
        try:
            payload = self._fetch_earnings() or {}
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("NASDAQ earnings calendar", company.ticker, exc)
            return _pending(
                "NASDAQ earnings calendar",
                "Calendario de resultados inaccesible ahora mismo.",
            )
        wanted = company.ticker.upper()
        coming = sorted(
            (
                e
                for e in (payload.get("events") or [])
                if str(e.get("symbol", "")).upper() == wanted and e.get("date")
            ),
            key=lambda e: str(e.get("date")),
        )
        if not coming:
            return _pending(
                "NASDAQ earnings calendar",
                f"Sin earnings de {wanted} en los próximos {EARNINGS_LOOKAHEAD_DAYS} días.",
            )
        nxt = coming[0]
        return {
            "status": "ok",
            "source": "NASDAQ earnings calendar",
            "next_date": nxt.get("date"),
            "time": nxt.get("time"),
            "eps_forecast": nxt.get("eps_forecast"),
            # El calendario NASDAQ no publica si la fecha esta confirmada: se
            # propaga lo que traiga el payload (normalmente None = desconocido)
            # y el consumidor no puede presentarla como firme.
            "confirmed": nxt.get("confirmed"),
        }

    # -- 5b. transcripcion -------------------------------------------------------
    def _collect_transcript(self, db: Session, company: Company) -> dict[str, Any]:
        row = db.scalar(
            select(Transcript)
            .where(Transcript.company_id == company.id)
            .order_by(desc(Transcript.id))
            .limit(1)
        )
        if row is None:
            return _pending(
                "transcripts",
                "Pendiente transcripción: sin fuente gratuita disponible.",
                action="Puede añadirse manualmente desde Fuentes.",
            )
        return {
            "status": "ok",
            "source": "transcripts",
            "title": row.title,
            "period": row.period,
        }

    # -- 6. IR -------------------------------------------------------------------
    def _ingest_ir(self, db: Session, company: Company) -> dict[str, Any]:
        ir_url = (getattr(company, "ir_url", None) or "").strip()
        if not ir_url:
            return _pending(
                "IR de la empresa",
                "Sin ir_url en el master; hueco marcado.",
                action="Falta la URL de relación con inversores en la ficha de la compañía.",
            )
        try:
            result = self._fetch_ir(ir_url, company.ticker.upper())
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log_source_failure("IR de la empresa", company.ticker, exc)
            return _pending(
                "IR de la empresa",
                "Web de relación con inversores inaccesible ahora mismo.",
                action="Puede añadirse manualmente desde Fuentes.",
            )
        items = getattr(result, "items", None) or []
        created = 0
        listed: list[dict[str, Any]] = []
        candidates = items[:MAX_IR_DOCUMENTS]
        known_urls = _existing_document_urls(db, [item.url for item in candidates if item.url])
        for item in candidates:
            listed.append({"title": item.title, "url": item.url})
            if not item.url or item.url in known_urls:
                continue
            known_urls.add(item.url)
            db.add(
                Document(
                    company_id=company.id,
                    title=item.title or f"IR release - {company.ticker}",
                    source_type="IR",
                    source_url=item.url,
                    metadata_={"provider": "company IR", "ir_url": ir_url},
                )
            )
            created += 1
        db.flush()
        errors = getattr(result, "errors", None) or []
        if not listed:
            return _pending(
                "IR de la empresa",
                f"IR sin releases detectados ({'; '.join(errors)[:200]}).",
                action="Puede añadirse manualmente desde Fuentes.",
            )
        return {
            "status": "ok",
            "source": f"company IR ({ir_url})",
            "items": listed,
            "documents_created": created,
        }

    # -- 7. tesis externas (sin paywalls) -----------------------------------------
    def _collect_external_theses(self, db: Session, company: Company) -> dict[str, Any]:
        rows = list(
            db.scalars(
                select(Document)
                .where(
                    Document.company_id == company.id,
                    Document.source_type == "external_thesis",
                )
                .order_by(desc(Document.id))
                .limit(10)
            ).all()
        )
        if not rows:
            return _pending(
                "tesis externas",
                "Sin tesis de terceros (no se scrapean paywalls).",
                action=EXTERNAL_THESIS_HOWTO,
            )
        return {
            "status": "ok",
            "source": "tesis externas (pegadas por el usuario)",
            "items": [{"title": r.title, "url": r.source_url} for r in rows],
        }

    # -- helpers de persistencia ---------------------------------------------------
    def _get_or_create_document(
        self, db: Session, company: Company, *, title: str, source_type: str, source_url: str
    ) -> Document:
        return get_or_create_source_document(
            db,
            company,
            title=title,
            source_type=source_type,
            source_url=source_url,
            metadata={"provider": source_type, "auto_ingested": True},
        )

    def _replace_facts(self, db: Session, company: Company, source_type: str) -> None:
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        # delete_financial_facts desvincula las referencias entrantes (FK NO
        # ACTION en Postgres) y respeta los hechos con correccion humana.
        delete_financial_facts(
            db,
            FinancialFact.company_id == company.id,
            FinancialFact.source_type == source_type,
            tenant_filter,
        )
        db.flush()
