"""Fondos y ETF que tienen una acción, con su peso (SEC Form N-PORT Data Sets).

«Escribe una acción y mira qué ETF la tienen»: todas las series registradas que
presentan N-PORT (ETF y fondos de inversión de EE. UU.), leídas del ZIP
trimestral oficial (``connectors.form_nport_dataset``). Determinista, sin
modelo, EUR 0. Identidad por CUSIP exacto (``investor_overlap._cusip``).

Dos listas: los fondos con más acciones (dónde está el volumen pasivo) y los
fondos donde más PESA (qué ETF temáticos la llevan como apuesta). Se guarda en
``public_source_documents`` / ``public_financial_facts`` (sin migración), un
documento por empresa y fichero, una fila por cifra con su informe N-PORT.
"""

from __future__ import annotations

import hashlib
import logging
import tempfile
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.models.entities import Company, ConnectorState
from app.models.public_market_data import PublicFinancialFact, PublicSourceDocument
from app.services.connectors import form_nport_dataset as nport
from app.services.data_source_health import get_data_source_registry
from app.services.institutional_holders import (
    _head_etag,
    _save_etag,
    linked_cusip_snapshot,
    universe_cusips,
)

_REGISTRY_KEY = "form_nport_dataset"

logger = logging.getLogger("gerarai.fund_holders")

PROVIDER = "sec_nport"
NAMESPACE = "secnport"
TOTAL = "__total__"
INTEGRITY_REF = "nport:component-integrity-v1"
TOP_N = 10
TOTAL_UNITS = {"nport.total.funds": "count", "nport.total.shares": "shares", "nport.total.value": "USD"}
FUND_FIELDS = {
    "nport.fund.shares": ("shares", "shares"),
    "nport.fund.value": ("value_usd", "USD"),
    "nport.fund.weight_pct": ("weight_pct", "pct"),
}
LIMITATIONS = (
    "N-PORT: fondos y ETF registrados en EE. UU.; la cartera pública es la del último mes de cada trimestre fiscal del fondo, con hasta 60 días de retraso.",
    "Cada fondo tiene su propia fecha de cartera (se muestra); no son todas del mismo día.",
    "Peso = % del patrimonio neto que declara el propio fondo.",
)


def summarize(latest: dict[str, nport.FundReport], cusip: str) -> dict[str, Any]:
    holders = [r for r in latest.values() if r.shares.get(cusip, Decimal(0)) > 0]
    total_shares = sum((r.shares[cusip] for r in holders), Decimal(0))
    values = [r.value.get(cusip) for r in holders]
    known_values = [value for value in values if value is not None]
    # Valor incompleto: se rechaza (None), nunca se fabrica un subtotal.
    total_value = sum(known_values, Decimal(0)) if len(known_values) == len(values) else None
    key = lambda r: (r.series_id, r.accession)  # noqa: E731
    top = sorted(holders, key=lambda r: (-r.shares[cusip], key(r)))[:TOP_N]
    by_weight = sorted((r for r in holders if r.weight.get(cusip) is not None), key=lambda r: (-(r.weight.get(cusip) or Decimal(0)), key(r)))[:TOP_N]
    return {"funds": len(holders), "shares": total_shares, "value": total_value, "top": top, "by_weight": by_weight}


def _concept(rep: nport.FundReport) -> str:
    return f"{rep.series_id or '-'}|{rep.display_name}"[:200]


def _listing_cusip(listing_key: str) -> str | None:
    """CUSIP con el que se calculó el snapshot (None = documento de antes de la vinculación)."""
    parts = listing_key.split(":")
    return parts[2] if len(parts) > 2 else None


def persist(db: Session, company: Company, cusip: str, summary: dict[str, Any], *, dataset: nport.NportDatasetRef, checksum: str) -> PublicSourceDocument | None:
    # El CUSIP va en el listing_key: corregir el CUSIP de la empresa crea un
    # snapshot nuevo en vez de servir las posiciones calculadas para el anterior.
    listing = f"nport:{dataset.label}:{cusip}"
    exists = db.scalar(select(PublicSourceDocument.id).where(
        PublicSourceDocument.company_id == company.id, PublicSourceDocument.listing_key == listing,
        PublicSourceDocument.provider == PROVIDER, PublicSourceDocument.checksum == checksum))
    if exists is not None:
        return None
    doc = PublicSourceDocument(company_id=company.id, listing_key=listing, provider=PROVIDER, source_url=dataset.url,
                               checksum=checksum, fetched_at=datetime.now(UTC), official=True)
    db.add(doc)
    db.flush()
    today = datetime.now(UTC).date()
    facts = [
        PublicFinancialFact(source_document_id=doc.id, metric=metric, value=Decimal(value), unit=unit, period_end=today,
                            fiscal_quarter=f"Q{dataset.quarter}", filed=None, concept_namespace=NAMESPACE, concept_name=TOTAL,
                            accession=None, confidence=Decimal(1), derived=True, derived_from_refs=[f"dataset:{dataset.url}", INTEGRITY_REF])
        for metric, value, unit in (("nport.total.funds", summary["funds"], "count"), ("nport.total.shares", summary["shares"], "shares"),
                                    ("nport.total.value", summary["value"], "USD"))
        if value is not None
    ]
    roles: dict[str, list[str]] = {}
    reps: dict[str, nport.FundReport] = {}
    for role in ("top", "by_weight"):
        for rep in summary[role]:
            roles.setdefault(rep.accession, []).append(role)
            reps[rep.accession] = rep
    for acc, rep in reps.items():
        tags = [*(f"role:{r}" for r in roles[acc]), f"cik:{rep.cik}"]
        if rep.net_assets is not None:
            tags.append(f"net_assets:{rep.net_assets}")
        for metric, value, unit in (("nport.fund.shares", rep.shares[cusip], "shares"), ("nport.fund.value", rep.value.get(cusip), "USD"),
                                    ("nport.fund.weight_pct", rep.weight.get(cusip), "pct")):
            if value is None:
                continue
            facts.append(PublicFinancialFact(
                source_document_id=doc.id, metric=metric, value=value, unit=unit, period_end=rep.report_date,
                fiscal_quarter=f"Q{(rep.report_date.month - 1) // 3 + 1}", filed=rep.filed, concept_namespace=NAMESPACE,
                concept_name=_concept(rep), accession=rep.accession, confidence=Decimal(1), derived=False, derived_from_refs=tags))
    db.add_all(facts)
    db.flush()
    return doc


def fund_holders(db: Session, ticker: str) -> dict[str, Any] | None:
    """Lectura para la ficha (sin red). None si el ticker no existe."""
    snap = linked_cusip_snapshot(db, ticker, provider=PROVIDER)
    if snap is None:
        return None
    base: dict[str, Any] = {"ticker": snap.company.ticker, "name": snap.company.name, "cusip": snap.cusip,
                            "identity_source": snap.identity, "limitations": list(LIMITATIONS),
                            "top_funds": [], "by_weight": []}
    if snap.status is not None:
        out_status: dict[str, Any] = {**base, "status": snap.status}
        if snap.reason is not None:
            out_status["reason"] = snap.reason
        return out_status
    doc = snap.doc
    assert doc is not None  # status None implica snapshot con documento
    totals: dict[str, float] = {}
    seen_totals: set[str] = set()
    observations: dict[str, list[PublicFinancialFact]] = {}
    recognized_accessions: set[str] = set()
    count_certifies_components = False
    for f in db.scalars(select(PublicFinancialFact).where(PublicFinancialFact.source_document_id == doc.id)):
        if f.concept_name == TOTAL and f.metric in TOTAL_UNITS:
            key = f.metric.rsplit(".", 1)[1]
            if key in seen_totals:
                # Multiple totals for a single metric are ambiguous, regardless of row order.
                totals.pop(key, None)
                continue
            seen_totals.add(key)
            if TOTAL_UNITS[f.metric] != f.unit or not f.value.is_finite() or not f.derived:
                continue
            marked = INTEGRITY_REF in (f.derived_from_refs or [])
            if key == "funds":
                count_certifies_components = marked
            # Historical counts and share quantities do not depend on the
            # money/weight component checks. Reported USD always does.
            if key != "value" or marked:
                totals[key] = float(f.value)
            continue
        field = FUND_FIELDS.get(f.metric)
        if not f.accession or field is None:
            continue
        recognized_accessions.add(f.accession)
        if f.unit == field[1] and not f.derived and f.value.is_finite():
            observations.setdefault(f.accession, []).append(f)
    if "funds" not in totals:
        return {**base, "status": "sin_datos"}

    top, by_weight, funds = [], [], []
    inconsistent = False
    missing_shares = missing_value = False
    for accession, facts in observations.items():
        # Accessions identify one report. Do not select an arbitrary date,
        # identity, or filing date when otherwise plausible facts disagree.
        identities = {(f.period_end, f.filed, f.concept_name) for f in facts}
        if len(identities) != 1 or len({f.metric for f in facts}) != len(facts):
            inconsistent = True
            continue
        observed_metrics = {f.metric for f in facts}
        missing_shares |= "nport.fund.shares" not in observed_metrics
        missing_value |= "nport.fund.value" not in observed_metrics
        if not count_certifies_components:
            facts = [f for f in facts if f.metric == "nport.fund.shares"]
            if not facts:
                continue
        period_end, filed, concept_name = identities.pop()
        series_id, _, name = concept_name.partition("|")
        row: dict[str, Any] = {"series_id": series_id, "name": name, "accession": accession,
                               "report_date": period_end.isoformat(), "filed": filed.isoformat() if filed else None,
                               "shares": None, "value_usd": None, "weight_pct": None,
                               "net_assets_usd": None, "filing_url": None}
        tags: set[str] = set()
        for f in facts:
            field = FUND_FIELDS[f.metric][0]
            row[field] = float(f.value)
            tags.update(f.derived_from_refs or [])
        ciks = {tag[4:] for tag in tags if tag.startswith("cik:")}
        if len(ciks) == 1:
            row["filing_url"] = nport.filing_index_url(ciks.pop(), accession)
        assets = {tag.split(":", 1)[1] for tag in tags if tag.startswith("net_assets:")}
        if len(assets) == 1:
            try:
                net_assets = Decimal(assets.pop())
                if net_assets.is_finite():
                    row["net_assets_usd"] = float(net_assets)
            except InvalidOperation:
                pass
        funds.append(row)
        if "role:top" in tags:
            top.append(row)
        if "role:by_weight" in tags and row["weight_pct"] is not None:
            by_weight.append(row)
    top.sort(key=lambda r: (-(r["shares"] or 0), r["series_id"], r["accession"]))
    by_weight.sort(key=lambda r: (-(r["weight_pct"] or 0), r["series_id"], r["accession"]))
    # The v1 count row exists even when no USD total can be written. Its
    # marker identifies the snapshot's per-fund semantics, not total USD.
    if not count_certifies_components:
        base["limitations"].append(
            "Snapshot N-PORT previo: integridad de importes y pesos no verificada hasta recalcular."
        )
    # Omitting an ambiguous/invalid report must not silently complete either total.
    missing_report = inconsistent or bool(recognized_accessions - observations.keys())
    if missing_report or missing_shares:
        totals.pop("shares", None)
    if missing_report or missing_value:
        totals.pop("value", None)
    if inconsistent:
        base["limitations"].append("Informes N-PORT con fechas o datos incompatibles: filas omitidas.")
    if "shares" not in totals or "value" not in totals or any(row["weight_pct"] is None for row in funds):
        base["limitations"].append(
            "Datos N-PORT incompletos: los importes o pesos con componentes ausentes no se presentan como totales completos."
        )
    return {**base, "status": "ok", "dataset": doc.listing_key.split(":")[1],
            "source": {"dataset_url": doc.source_url, "page": nport.DATASETS_PAGE, "fetched_at": doc.fetched_at.isoformat() if doc.fetched_at else None},
            "totals": {"funds": int(totals["funds"]), "shares": totals.get("shares"), "value_usd": totals.get("value")},
            "top_funds": top, "by_weight": by_weight}


def ingest_reports(db: Session, reports: dict[str, nport.FundReport], dataset: nport.NportDatasetRef, checksum: str,
                   cusips: dict[str, Company]) -> dict[str, Any]:
    latest = nport.latest_by_series(reports)
    if not latest:
        # Sin informes válidos no se guarda nada: un parser que devuelve {}
        # (cabeceras o fechas cambiadas, sin lanzar) no puede convertirse en
        # «0 fondos» ni marcar el fichero como procesado (congelaría el
        # reintento). N/D y a reintentar en la próxima pasada.
        return {"status": "sin_datos", "reason": "el fichero no trae informes N-PORT válidos", "dataset": dataset.label,
                "series": 0, "companies": 0}
    stored = 0
    for cusip, company in cusips.items():
        summary = summarize(latest, cusip)
        # Snapshot aunque no haya fondos: sin documento la ficha serviría el
        # trimestre anterior como si fuera el actual, y el refresh no sabría
        # que esta empresa ya está procesada para este fichero.
        if persist(db, company, cusip, summary, dataset=dataset, checksum=checksum) is not None:
            stored += 1
    db.commit()
    return {"status": "ok", "dataset": dataset.label, "series": len(latest), "companies": stored}


def refresh_fund_holders(db: Session | None = None, client: httpx.Client | None = None) -> dict[str, Any]:
    """Job semanal: si la SEC publicó un ZIP N-PORT nuevo (~460 MB), recalcula. Nunca lanza."""
    import os

    from app.core.config import get_settings
    from app.core.database import SessionLocal

    own_db = db is None
    session = db or SessionLocal()
    http = client or httpx.Client(timeout=300, follow_redirects=True, headers={"User-Agent": get_settings().sec_user_agent})
    path = None
    registry = get_data_source_registry()
    started = time.perf_counter()
    try:
        page = http.get(nport.DATASETS_PAGE)
        page.raise_for_status()
        refs = nport.list_datasets(page.text)
        if not refs:
            registry.record_failure(_REGISTRY_KEY, "la pagina de la SEC no lista ficheros N-PORT")
            return {"status": "sin_datos", "reason": "la página de la SEC no lista ficheros N-PORT"}
        ref = refs[0]
        cusips = universe_cusips(session)
        if not cusips:
            return {"status": "sin_datos", "reason": "ninguna empresa con CUSIP verificado"}
        # Procesado = TODAS las empresas del universo tienen documento de este
        # fichero; una sola sin procesar obliga a recalcular (persist es
        # idempotente por empresa y checksum, así que solo se guardan las nuevas).
        # Procesado = TODAS las empresas del universo tienen documento de este
        # fichero CALCULADO CON SU CUSIP ACTUAL; un documento sin CUSIP grabado
        # (anterior a la vinculación) o con otro CUSIP obliga a recalcular, así
        # corregir la identidad de una empresa invalida su snapshot.
        company_cusip = {company.id: cusip for cusip, company in cusips.items()}
        rows = session.execute(select(PublicSourceDocument.company_id, PublicSourceDocument.listing_key).where(
            PublicSourceDocument.provider == PROVIDER, PublicSourceDocument.source_url == ref.url)).all()
        processed = {cid for cid, key in rows if _listing_cusip(key) is not None and _listing_cusip(key) == company_cusip.get(cid)}
        # El salto no vale solo por URL: si la SEC republica el mismo ZIP con
        # contenido corregido (otro ETag), hay que recalcular.
        head_etag = _head_etag(http, ref.url)
        state = session.scalars(select(ConnectorState).where(
            ConnectorState.connector == _REGISTRY_KEY,
            ConnectorState.company_id.is_(None),
            ConnectorState.feed_url == ref.url)).first()
        etag_changed = bool(state is not None and state.etag and head_etag and state.etag != head_etag)
        # Datos procesados ANTES de la vigilancia por ETag (o con el HEAD
        # caído aquel día): sin ETag guardado el salto «sin_cambios» se
        # repetiría para siempre aunque la SEC republicara el ZIP. Si la SEC
        # sí sirve ETag y no hay ninguno guardado, hay que descargar una vez
        # y fijarlo (migración pre-ETag).
        etag_missing = bool(head_etag) and not (state is not None and state.etag)
        if not etag_changed and not etag_missing and all(company.id in processed for company in cusips.values()):
            registry.record_success(_REGISTRY_KEY, (time.perf_counter() - started) * 1000)
            return {"status": "sin_cambios", "dataset": ref.url}
        digest = hashlib.sha256()
        handle = tempfile.NamedTemporaryFile(prefix="secnport_", suffix=".zip", delete=False)  # noqa: SIM115 - se borra al final
        path = handle.name
        with handle, http.stream("GET", ref.url) as resp:
            resp.raise_for_status()
            etag = resp.headers.get("etag")
            for chunk in resp.iter_bytes(1 << 20):
                digest.update(chunk)
                handle.write(chunk)
        result = ingest_reports(session, nport.parse_dataset(path, set(cusips)), ref, digest.hexdigest(), cusips)
        if result.get("status") != "ok":
            # Dataset ilegible: no se afirma salud ni se fija el ETag.
            registry.record_failure(_REGISTRY_KEY, f"dataset ilegible: {result.get('reason', '')[:120]}")
            return result
        _save_etag(session, _REGISTRY_KEY, ref.url, state, etag or head_etag)
        registry.record_success(_REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return result
    except Exception as exc:  # noqa: BLE001 - job programado
        registry.record_failure(_REGISTRY_KEY, type(exc).__name__)
        logger.warning("fund_holders refresh fallo: %s", redact_secrets(str(exc)))
        session.rollback()
        return {"status": "error", "error": redact_secrets(str(exc))[:300]}
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
        if client is None:
            http.close()
        if own_db:
            session.close()
