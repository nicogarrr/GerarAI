"""Investigación incremental: caché por ticker y cola de precálculo (P0).

Problema: ``ThesisService.generate`` ya era idempotente por huella de
evidencia, pero el atajo llegaba DESPUÉS de recoger evidencia (red),
correr el pipeline de expertos (LLM), construir el modelo fundamental y
valorar. Repetir la investigación de un ticker sin cambios costaba lo
mismo que hacerla de cero.

Piezas:

1. **Huella material barata** (``material_fingerprint``): hash solo-BD de
   lo que alimenta la tesis —documentos, hechos financieros, noticias
   guardadas, último precio— más las versiones de motor/prompt/convención
   e idioma. Sin red y sin LLM: unas consultas indexadas por empresa.
2. **Caché por ticker**: la huella se estampa en
   ``ThesisVersion.valuation_basis["material_fingerprint"]`` al persistir
   (sin migración) y se espeja en Redis por tenant+ticker con TTL. Si la
   huella actual coincide con la de la última versión y ésta es reciente
   (``research_cache_max_age_hours``, 20 h por defecto: la misma ventana
   de coalescencia de ``review_theses``), ``generate`` devuelve la versión
   existente sin tocar red ni LLM. La ventana de frescura es la red de
   seguridad: pasado ese plazo se vuelve a recoger evidencia externa
   aunque la BD no haya cambiado, así que un filing aún no ingerido no
   queda tapado para siempre por la caché. La BD manda; Redis es solo
   espejo/observabilidad y todo es fail-open.
3. **Cola de precálculo** (``plan_precompute`` + actor
   ``precompute_research``): recorre cartera primero y watchlist después
   (respetando ``WatchItem.auto_analysis_enabled``), salta los tickers
   con caché vigente y encola el resto por la vía existente
   (``review_theses`` por ticker, coalescido), con tope por corrida.
   Apagado por defecto (``research_precompute_enabled``): encenderlo
   gasta la misma generación que haría la revisión, solo que antes de
   que el usuario abra la ficha.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.redis_client import redis_client_with_backoff, redis_down
from app.core.tenancy import tenant_filters
from app.models import (
    Company,
    Document,
    FinancialFact,
    MarketPrice,
    NewsEvent,
    Position,
    ThesisVersion,
    WatchItem,
)
from app.valuation.engines.base import MODEL_VERSION
from app.valuation.margin_convention import MARGIN_OF_SAFETY_CONVENTION

logger = logging.getLogger(__name__)

MATERIAL_FINGERPRINT_KEY = "material_fingerprint"
CACHE_PREFIX = "research_ticker"

_stats: dict[str, int] = {"hits": 0, "misses": 0}
_stats_lock = threading.Lock()

_redis_state: dict[str, Any] = {"client": None, "down_until": 0.0}


def _redis_client():
    return redis_client_with_backoff(
        _redis_state,
        connect_timeout=0.5,
        socket_timeout=0.5,
        verify_ping=True,
        unavailable_log="Redis unavailable for research cache",
        log_logger=logger,
    )


def research_cache_stats() -> dict[str, Any]:
    """Aciertos/fallos del atajo incremental en este proceso."""
    with _stats_lock:
        hits, misses = _stats["hits"], _stats["misses"]
    total = hits + misses
    return {
        "hits": hits,
        "misses": misses,
        "total": total,
        "hit_rate": (hits / total * 100) if total else 0.0,
    }


def reset_research_cache_stats() -> None:
    with _stats_lock:
        _stats["hits"] = 0
        _stats["misses"] = 0


def _record(hit: bool) -> None:
    with _stats_lock:
        _stats["hits" if hit else "misses"] += 1


def material_fingerprint(
    db: Session,
    company: Company,
    *,
    prompt_version: str,
    language: str,
) -> str:
    """Huella barata (solo BD) de la evidencia que alimenta la tesis.

    Mismo contenido material que la huella completa de ``ThesisService``
    en lo que depende de la BD (documentos, hechos, noticias, precio),
    sin los campos que solo se conocen tras valorar (status, gates):
    si nada de esto cambió y las versiones de motor/prompt/convención e
    idioma son las mismas, la valoración y la narrativa serían las
    mismas. La identidad es el CONTENIDO, nunca la fila: sin ids ni
    ``updated_at`` (re-ingerir el mismo filing/hecho/noticia crea filas
    nuevas o toca ``updated_at`` y antes eso solo ya versionaba la tesis
    con el mismo resumen, p. ej. ASTS v52-v75). Filas duplicadas con el
    mismo contenido cuentan una vez (conjuntos ordenados).
    """
    digest = hashlib.sha256()

    def feed(*parts: Any) -> None:
        digest.update("\x1f".join("" if p is None else str(p) for p in parts).encode("utf-8"))
        digest.update(b"\x1e")

    feed("ticker", company.ticker)
    feed("model_version", MODEL_VERSION)
    feed("margin_of_safety_convention", MARGIN_OF_SAFETY_CONVENTION)
    feed("prompt_version", prompt_version)
    feed("language", language)

    documents = {
        (
            checksum
            or "|".join(
                str(part or "")
                for part in (
                    title,
                    source_type,
                    source_url,
                    published_at.isoformat() if published_at else None,
                )
            )
        )
        for checksum, title, source_type, source_url, published_at in db.execute(
            select(
                Document.checksum,
                Document.title,
                Document.source_type,
                Document.source_url,
                Document.published_at,
            ).where(Document.company_id == company.id, *tenant_filters(db, Document))
        )
    }
    for document in sorted(documents):
        feed("doc", document)

    facts = {
        "|".join(
            str(part if part is not None else "")
            for part in (metric, period, value, unit, is_reported, source_type, filed)
        )
        for metric, period, value, unit, is_reported, source_type, filed in db.execute(
            select(
                FinancialFact.metric,
                FinancialFact.period,
                FinancialFact.value,
                FinancialFact.unit,
                FinancialFact.is_reported,
                FinancialFact.source_type,
                FinancialFact.filed,
            ).where(
                FinancialFact.company_id == company.id,
                *tenant_filters(db, FinancialFact),
            )
        )
    }
    for fact in sorted(facts):
        feed("fact", fact)

    news = {
        "|".join(
            str(part if part is not None else "")
            for part in (title, date.isoformat() if date else None, source, url)
        )
        for title, date, source, url in db.execute(
            select(NewsEvent.title, NewsEvent.date, NewsEvent.source, NewsEvent.url).where(
                NewsEvent.company_id == company.id, *tenant_filters(db, NewsEvent)
            )
        )
    }
    for item in sorted(news):
        feed("news", item)

    market_price = db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id)
        .order_by(desc(MarketPrice.date))
        .limit(1)
    )
    if market_price is not None:
        feed("price", market_price.date.isoformat(), market_price.close)
    else:
        feed("price", None)

    # Biblioteca etiquetada con el ticker (nota propia, tesis adoptada/
    # forkeada y sus correcciones): alimenta la seccion documental de la
    # tesis, asi que adoptarla, sincronizarla o corregirla es evidencia
    # material nueva. Sin esto la cache devolvia la tesis anterior.
    from app.services.thesis_context import library_evidence_identity

    feed("library_evidence", library_evidence_identity(db, company))

    return digest.hexdigest()


def latest_thesis(db: Session, company_id: int) -> ThesisVersion | None:
    return db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == company_id)
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )


def thesis_is_fresh(
    thesis: ThesisVersion,
    *,
    max_age_hours: float,
    now: datetime | None = None,
) -> bool:
    """True si la versión se creó dentro de la ventana de frescura."""
    created = getattr(thesis, "created_at", None)
    if created is None or max_age_hours <= 0:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current - created <= timedelta(hours=max_age_hours)


def cache_key(tenant_id: int, ticker: str) -> str:
    return f"{CACHE_PREFIX}:tenant:{tenant_id}:{ticker.strip().upper()}"


def remember_research(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    fingerprint: str,
    max_age_hours: float,
) -> None:
    """Espeja la caché del ticker en Redis (fail-open, solo con tenant)."""
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or not company.ticker:
        return
    client = _redis_client()
    if client is None:
        return
    payload = json.dumps(
        {
            "thesis_id": thesis.id,
            "version": thesis.version,
            "status": thesis.status,
            "material_fingerprint": fingerprint,
            "stored_at": datetime.now(UTC).isoformat(),
        }
    )
    try:
        client.set(
            cache_key(tenant_id, company.ticker),
            payload,
            ex=max(60, int(max_age_hours * 3600)),
        )
    except Exception as exc:  # noqa: BLE001 - la caché nunca rompe la tesis
        logger.debug("research cache write failed for %s: %s", company.ticker, exc)
        redis_down(_redis_state)


def read_research_cache(tenant_id: int, ticker: str) -> dict[str, Any] | None:
    """Lee el espejo Redis de un ticker; None sin tenant, sin dato o caído."""
    if type(tenant_id) is not int or not (ticker or "").strip():
        return None
    client = _redis_client()
    if client is None:
        return None
    try:
        raw = client.get(cache_key(tenant_id, ticker))
    except Exception as exc:  # noqa: BLE001 - fail-open
        logger.debug("research cache read failed for %s: %s", ticker, exc)
        redis_down(_redis_state)
        return None
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def cached_thesis_if_unchanged(
    db: Session,
    company: Company,
    *,
    prompt_version: str,
    language: str,
    max_age_hours: float,
) -> ThesisVersion | None:
    """Última versión si la evidencia material no cambió y sigue fresca.

    None en cualquier otro caso (sin versión previa, sin huella estampada
    —versiones anteriores a esta pieza—, huella distinta o ventana de
    frescura vencida): el llamador sigue la generación completa.
    """
    existing = latest_thesis(db, company.id)
    if existing is None:
        _record(False)
        return None
    basis = existing.valuation_basis if isinstance(existing.valuation_basis, dict) else {}
    stamped = basis.get(MATERIAL_FINGERPRINT_KEY)
    if not stamped or not thesis_is_fresh(existing, max_age_hours=max_age_hours):
        _record(False)
        return None
    fingerprint = material_fingerprint(
        db, company, prompt_version=prompt_version, language=language
    )
    if fingerprint != stamped:
        _record(False)
        return None
    _record(True)
    remember_research(
        db, company, existing, fingerprint=fingerprint, max_age_hours=max_age_hours
    )
    logger.info(
        "investigación incremental: %s sin cambios materiales, se reutiliza la versión %s",
        company.ticker,
        existing.version,
    )
    return existing


def stamp_material_fingerprint(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    prompt_version: str,
    language: str,
    max_age_hours: float,
) -> str:
    """Estampa la huella material vigente en la versión y espeja en Redis.

    Se calcula DESPUÉS de recoger evidencia, para que la próxima
    comprobación compare contra el estado de BD ya ingerido.
    """
    fingerprint = material_fingerprint(
        db, company, prompt_version=prompt_version, language=language
    )
    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    thesis.valuation_basis = {**basis, MATERIAL_FINGERPRINT_KEY: fingerprint}
    remember_research(
        db, company, thesis, fingerprint=fingerprint, max_age_hours=max_age_hours
    )
    return fingerprint


def precompute_candidates(db: Session) -> list[Company]:
    """Empresas a precálcular: cartera primero, watchlist después.

    Respeta la pausa de auto-análisis de la watchlist
    (``auto_analysis_enabled``); las posiciones en cartera siempre entran.
    Deduplica por ticker conservando la prioridad de cartera.
    """
    tenant_id = db.info.get("tenant_id")
    ordered_tickers: list[str] = []
    seen: set[str] = set()

    position_company_ids = [
        int(cid)
        for cid in db.scalars(
            select(Position.company_id)
            .where(*tenant_filters(db, Position))
            .order_by(Position.company_id)
        ).all()
        if cid is not None
    ]
    if position_company_ids:
        tickers_by_id = {
            int(cid): str(ticker).upper()
            for cid, ticker in db.execute(
                select(Company.id, Company.ticker).where(
                    Company.id.in_(sorted(set(position_company_ids)))
                )
            ).all()
        }
        for cid in position_company_ids:
            ticker = tickers_by_id.get(cid)
            if ticker and ticker not in seen:
                seen.add(ticker)
                ordered_tickers.append(ticker)

    watch_query = select(WatchItem.symbol).where(
        WatchItem.auto_analysis_enabled.is_(True), *tenant_filters(db, WatchItem)
    )
    if type(tenant_id) is int:
        watch_query = watch_query.where(WatchItem.tenant_id == tenant_id)
    for symbol in db.scalars(watch_query.order_by(WatchItem.id)).all():
        ticker = str(symbol or "").strip().upper()
        if ticker and ticker not in seen:
            seen.add(ticker)
            ordered_tickers.append(ticker)

    if not ordered_tickers:
        return []
    companies = {
        str(c.ticker).upper(): c
        for c in db.scalars(
            select(Company).where(Company.ticker.in_(ordered_tickers))
        ).all()
    }
    return [companies[t] for t in ordered_tickers if t in companies]


def plan_precompute(
    db: Session,
    *,
    prompt_version: str,
    language: str,
    max_age_hours: float,
    limit: int,
) -> dict[str, Any]:
    """Qué tickers necesitan precálculo y cuáles ya están en caché.

    No encola nada: devuelve el plan para que el actor encole por la vía
    existente (``review_theses`` coalescido por ticker). El tope limita
    el gasto por corrida; el resto queda para la siguiente.
    """
    candidates = precompute_candidates(db)
    to_enqueue: list[str] = []
    cache_hits: list[str] = []
    for company in candidates:
        hit = cached_thesis_if_unchanged(
            db,
            company,
            prompt_version=prompt_version,
            language=language,
            max_age_hours=max_age_hours,
        )
        if hit is not None:
            cache_hits.append(company.ticker)
        elif len(to_enqueue) < max(0, limit):
            to_enqueue.append(company.ticker)
    return {
        "considered": len(candidates),
        "cache_hits": cache_hits,
        "to_enqueue": to_enqueue,
        "deferred": max(0, len(candidates) - len(cache_hits) - len(to_enqueue)),
    }
