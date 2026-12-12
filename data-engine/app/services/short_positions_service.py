"""Explicit on-demand refresh, persisted reads, no provider work in GET."""
from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, ConnectorState
from app.services.cnmv_mapping import resolve_issuer
from app.services.connectors.amf_vad import aggregate_by_isin as amf_aggregate_by_isin
from app.services.connectors.amf_vad import fetch_current as fetch_amf_vad_current
from app.services.connectors.amf_vad import rows_for_isin as amf_rows_for_isin
from app.services.connectors.cnmv_shorts import fetch_positions
from app.services.connectors.short_interest import fetch_short_interest, fetch_short_volume
from app.services.data_health_service import utc
from app.services.number_format import format_number_es

CONNECTOR = "public_shorts"
# A24-4: job diario de cortos tras flag apagado. Sin el, los cortos solo se
# refrescaban bajo demanda (ficha/Cerebro) y tesis/alertas no reaccionaban
# a un aumento si nadie abria la ficha.
SHORTS_JOB_FLAG_ENV = "GERARAI_SHORTS_REFRESH_JOB_ENABLED"


def shorts_refresh_job_enabled(env: dict | None = None) -> bool:
    import os

    source = os.environ if env is None else env
    return str(source.get(SHORTS_JOB_FLAG_ENV, "")).strip().lower() in {"1", "true", "yes", "on"}


def _state(db: Session, company: Company) -> ConnectorState | None:
    tenant = db.info.get("tenant_id")
    if tenant is None:
        raise ValueError("Tenant context required")
    return db.scalar(select(ConnectorState).where(ConnectorState.tenant_id == tenant,
                     ConnectorState.company_id == company.id, ConnectorState.connector == CONNECTOR,
                     ConnectorState.feed_url == "public-shorts"))


def read_shorts(db: Session, company: Company) -> dict:
    state = _state(db, company)
    payload = state.metadata_ if state and isinstance(state.metadata_, dict) else {}
    stamp = utc(state.last_success_at) if state else None
    now = datetime.now(UTC)
    invalid_stamp = bool(payload) and (stamp is None or stamp > now)
    stale = bool(stamp and now - stamp > timedelta(days=4))
    invalid_date = False
    stale_settlement = False
    if payload.get("source") == "FINRA":
        try:
            trade_date = date.fromisoformat(payload["date"])
            invalid_date = trade_date > datetime.now(UTC).date()
            stale = stale or (datetime.now(UTC).date() - trade_date > timedelta(days=4))
        except (KeyError, TypeError, ValueError):
            invalid_date = True
        interest = payload.get("short_interest")
        if isinstance(interest, dict):
            try:
                settlement = date.fromisoformat(interest["settlement_date"])
                invalid_date = invalid_date or settlement > now.date()
                # Same conservative freshness window used by FINRA alerts.
                # A new daily-volume observation cannot rejuvenate this series.
                stale_settlement = now.date() - settlement > timedelta(days=35)
                stale = stale or stale_settlement
            except (KeyError, TypeError, ValueError):
                invalid_date = True
    return {"ticker": company.ticker, "status": "degraded" if invalid_stamp or invalid_date or (state and state.consecutive_errors) else "stale" if stale else "available" if payload else "empty",
            "fetched_at": stamp.isoformat() if stamp else None, "data": payload or None,
            "reason": "Fecha de consulta ausente o futura: no se puede verificar la antigüedad del dato guardado." if invalid_stamp else "Fecha FINRA ausente, inválida o futura: no se puede verificar la vigencia del dato guardado." if invalid_date else "No hay mapeo revisado para esta bolsa o empresa." if state and state.last_error == "UnsupportedMarket" else "La fuente no devolvió datos verificables; el dato anterior conserva su fecha." if state and state.consecutive_errors else "Fecha de liquidación FINRA de hace más de 35 días; el volumen diario conserva su propia fecha." if stale_settlement else "Consulta o fecha de negociación fuera del límite de 4 días." if stale else "No hay consulta almacenada. Usa Actualizar para consultar la fuente pública." if not payload else None}



async def refresh_shorts(db: Session, company: Company) -> dict:
    tenant = db.info.get("tenant_id")
    if tenant is None:
        raise ValueError("Tenant context required")
    if db.get_bind().dialect.name == "postgresql":
        key = int.from_bytes(hashlib.sha256(f"public-shorts:{tenant}:{company.id}".encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
    state = _state(db, company)
    now = datetime.now(UTC)
    if state and state.last_started_at and now - utc(state.last_started_at) < timedelta(hours=1):
        return read_shorts(db, company)
    if state is None:
        state = ConnectorState(tenant_id=db.info["tenant_id"], company_id=company.id,
                               connector=CONNECTOR, feed_url="public-shorts")
        db.add(state)
    previous = dict(state.metadata_ or {})
    ticker, exchange = company.ticker, company.exchange.upper()
    issuer = resolve_issuer(ticker)
    state_id = state.id
    state.last_started_at = now
    db.commit()
    state_id = state_id or state.id
    # End any refresh SELECT transaction before awaiting a provider.
    db.commit()
    try:
        if issuer:
            payload = await fetch_positions(issuer)
        elif exchange in {"NASDAQ", "NYSE", "AMEX", "NYSEARCA", "NYSE ARCA", "US"} and "." not in ticker:
            async with httpx.AsyncClient(timeout=5) as client:
                row = await fetch_short_volume(ticker, client=client, lookback_days=4)
                interest = await fetch_short_interest(ticker, client=client)
            if row is None:
                raise ValueError("No FINRA row")
            if date.fromisoformat(row["date"]) > now.date():
                raise ValueError("Future FINRA trade date")
            payload = {**row, "short_interest": interest, "source": "FINRA", "kind": "OFICIAL", "ratio_kind": "DERIVADO",
                       "note": "Volumen corto diario fuera de bolsa, no posiciones abiertas ni porcentaje total del mercado. No implica sentimiento bajista por sí solo."}
        elif exchange in {"EURONEXT PARIS", "EPA", "PAR", "XPAR", "SBF"}:
            # AMF VAD: posiciones cortas netas públicas por TITULAR (>=0,5%,
            # UE 236/2012; Francia no adoptó el régimen agregado SSR 2025).
            # El fichero es el mismo para todas las empresas: cacheado por
            # proceso (12 h, single-flight); el sync connector corre en hilo para no bloquear
            # el loop (pacer global "amf", 1 req/s entre procesos).
            if not (company.isin or "").strip():
                raise ValueError("empresa FR sin ISIN: no se puede cuadrar identidad VAD")
            rows = await asyncio.to_thread(fetch_amf_vad_current)
            vigentes = amf_rows_for_isin(rows, company.isin)
            agregado = amf_aggregate_by_isin(vigentes)
            payload = {
                "source": "AMF-VAD",
                "kind": "OFICIAL",
                "licence": "AMF - Licence Ouverte v2.0",
                "delay": "publicación diaria hábil AMF, ~T+2",
                "threshold": "posiciones cortas netas >=0,5% del capital, públicas con titular (UE 236/2012)",
                "isin": company.isin.strip().upper(),
                "positions": [
                    {
                        "holder": row.holder_name,
                        "lei": row.holder_lei,
                        "percent": row.ratio_pct,
                        "position_date": row.position_start.isoformat(),
                        "publication_date": row.publication_start.isoformat(),
                    }
                    for row in vigentes
                ],
                # Suma de titulares: DERIVADO del dato oficial por titular.
                "public_total_percent": agregado.get(company.isin.strip().upper()),
                "ratio_kind": "DERIVADO",
                "source_url": "https://www.data.gouv.fr/datasets/historique-des-positions-courtes-nettes-sur-actions-rendues-publiques-depuis-le-1er-novembre-2012",
                "note": (
                    "Posiciones cortas netas públicas por titular (AMF, >=0,5%): "
                    "solo lo declarado público, no el total del mercado. Sin filas "
                    "vigentes no es 0: es N/D."
                ),
            }
        else:
            state.last_error = "UnsupportedMarket"
            state.consecutive_errors = (state.consecutive_errors or 0) + 1
            db.commit()
            return read_shorts(db, company)
        state = db.get(ConnectorState, state_id)
        state.metadata_ = payload
        state.last_success_at = now
        state.consecutive_errors = 0
        state.last_error = None
        emit_shorts_increase(db, company, previous, payload, now)
    except Exception as exc:  # noqa: BLE001 - never expose upstream strings/secrets
        state = db.get(ConnectorState, state_id)
        state.consecutive_errors = (state.consecutive_errors or 0) + 1
        state.last_error = type(exc).__name__
    db.commit()
    return read_shorts(db, company)



def emit_shorts_increase(db: Session, company: Company, previous: dict, current: dict, now: datetime) -> None:
    """Open positions only. Daily FINRA short volume is never a position signal."""
    from app.models import Position, WatchItem
    from app.services.review_alert_service import ReviewAlertService

    # Solo valores que el tenant sigue: abrir la ficha de cualquier ticker no
    # debe generar alertas de un valor que no está en cartera ni watchlist.
    held = db.scalar(
        select(Position.id)
        .where(
            Position.company_id == company.id,
            Position.quantity > 0,
            *tenant_filters(db, Position),
        )
        .limit(1)
    )
    watched = db.scalar(
        select(WatchItem.id)
        .where(
            func.upper(WatchItem.symbol) == company.ticker.upper(),
            *tenant_filters(db, WatchItem),
        )
        .limit(1)
    )
    if held is None and watched is None:
        return
    parts = None
    message = None
    source_url = None
    if (current.get("source") in {"CNMV", "AMF-VAD"}
            and previous.get("source") == current.get("source")):
        # Same set of public holders avoids treating disclosure-threshold entry
        # as a real increase in the market's total open short interest.
        fuente = current["source"]  # CNMV (ES) o AMF-VAD (FR): mismo régimen 0,5%
        old = {r["holder"]: r for r in previous.get("positions", [])}
        new = {r["holder"]: r for r in current.get("positions", [])}
        valid_dates = bool(old and old.keys() == new.keys())
        advanced = False
        observation_dates = []
        if valid_dates:
            for holder in old:
                try:
                    before_date = date.fromisoformat(old[holder]["position_date"])
                    after_date = date.fromisoformat(new[holder]["position_date"])
                except (ValueError, TypeError, KeyError):
                    valid_dates = False
                    break
                # Conservative alert policy: never infer a fresh increase from
                # future, stale or backward holder disclosures. Public CNMV
                # positions can remain legally current for longer; we keep
                # them in the panel but do not call them a fresh increase.
                if not (before_date <= after_date <= now.date()
                        and now.date() - after_date <= timedelta(days=35)):
                    valid_dates = False
                    break
                if new[holder]["percent"] != old[holder]["percent"] and after_date <= before_date:
                    valid_dates = False
                    break
                advanced = advanced or after_date > before_date
                observation_dates.append(after_date.isoformat())
        if valid_dates and advanced:
            before = previous.get("public_total_percent")
            after = current.get("public_total_percent")
            if before is not None and after is not None and after > before:
                message = (f"{company.ticker}: suma de posiciones cortas públicas {fuente} "
                           f"{format_number_es(before, 4)}% → {format_number_es(after, 4)}% (fechas de posición {min(observation_dates)} a {max(observation_dates)}). Mismos titulares; solo posiciones públicas >=0,5%, no el total del mercado.")
                parts = [fuente, *[f"{k}:{v['position_date']}:{v['percent']}" for k, v in sorted(new.items())]]
                source_url = current.get("source_url")
    interest = current.get("short_interest")
    if isinstance(interest, dict):
        stamp = interest.get("settlement_date")
        try:
            settled = date.fromisoformat(str(stamp)[:10])
        except ValueError:
            settled = None
        before, after = interest.get("previous_short_interest"), interest.get("short_interest")
        if (settled and timedelta(0) <= now.date() - settled <= timedelta(days=35)
                and before is not None and before > 0 and after is not None and after > before):
            message = (f"{company.ticker}: posiciones cortas FINRA {format_number_es(before, 0)} → {format_number_es(after, 0)} acciones "
                       f"a {stamp}. No es volumen corto diario ni porcentaje del capital.")
            parts = ["FINRA", str(stamp), str(after), str(before)]
            source_url = interest.get("source_url")
    if parts and message and source_url:
        ReviewAlertService().emit_alert(
            db, company_id=company.id, alert_type="shorts_rising", severity="medium",
            title=f"Posiciones cortas en aumento: {company.ticker}", message=message,
            fingerprint_parts=["shorts_rising", str(company.id), *parts],
            metadata={"source_url": source_url, "observed_at": now.isoformat(), "kind": "DERIVADO"},
        )


async def refresh_shorts_for_tenant(db: Session, *, limit: int = 50) -> dict:
    """Refresca cortos de cartera+seguimiento del tenant (job A24-4).

    Tras ``GERARAI_SHORTS_REFRESH_JOB_ENABLED`` apagado: sin red y sin
    escritura. Reusa ``refresh_shorts`` (throttle 1 h por empresa y
    ``emit_shorts_increase`` solo para valores seguidos), acotado a
    ``limit`` empresas por corrida. Un fallo por empresa no tumba el resto.
    """
    if not shorts_refresh_job_enabled():
        return {"status": "disabled", "flag": SHORTS_JOB_FLAG_ENV, "refreshed": 0}
    from app.models import Position, WatchItem

    tenant = db.info.get("tenant_id")
    if tenant is None:
        raise ValueError("Tenant context required")
    company_ids = set(db.scalars(
        select(Position.company_id).where(
            Position.quantity > 0, *tenant_filters(db, Position)
        )
    ).all())
    symbols = {
        str(s).upper()
        for s in db.scalars(select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))).all()
        if s
    }
    if symbols:
        company_ids.update(db.scalars(
            select(Company.id).where(func.upper(Company.ticker).in_(sorted(symbols)))
        ).all())
    companies = db.scalars(
        select(Company).where(Company.id.in_(sorted(company_ids))).limit(limit)
    ).all() if company_ids else []
    refreshed = errors = 0
    for company in companies:
        try:
            await refresh_shorts(db, company)
            refreshed += 1
        except Exception:  # noqa: BLE001 - una empresa no tumba la corrida
            db.rollback()
            errors += 1
    return {"status": "ok", "candidates": len(companies), "refreshed": refreshed, "errors": errors}
