"""Senales insider a partir de Form 4 (SEC EDGAR, gratis).

Senales (codigo P = compra en mercado abierto O privada; el XML no
siempre lo distingue, asi que los textos nunca afirman "mercado abierto"):
- cluster_buy: >=3 insiders distintos comprando (codigo P) en 30 dias.
- c_suite_buy: el CEO/CFO compra (codigo P).
- big_buy: una compra (codigo P) supera 1M USD.

Enganche minimo con Telegram (notification_service): `maybe_notify_insider_buy`
solo actua si INSIDER_ALERTS_ENABLED=true y nunca rompe el flujo (todo
envuelto en try/except -> devuelve {"status": "skipped", ...}).
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime
from threading import BoundedSemaphore, Lock
from typing import Any

from app.core.config import get_settings
from app.core.errors import redact_secrets
from app.services.connectors import form4 as form4_connector
from app.services.pdmr_monetary_quality import transaction_money
from app.services.provenance import Coverage, SourceKind, provenance
from app.services.tx_release import release_read_transaction

CLUSTER_MIN_INSIDERS = 3
CLUSTER_WINDOW_DAYS = 30
BIG_BUY_THRESHOLD_USD = 1_000_000.0
#: Signals are current events, not history: only buys within this window
#: of the newest transaction in the sample can signal. Without it a quiet
#: ticker surfaced 2021 buys as if they were news (ASTS, 2026-12-13).
SIGNAL_RECENCY_DAYS = 365

#: Timeout por fetch de filing XML (segundos). El conector usa 30 fijos;
#: aquí creamos cliente propio acotado cuando el llamante no inyecta uno.
FILING_FETCH_TIMEOUT_SECONDS = 15.0
#: TTL del XML por accession (los filings SEC son inmutables; la caché solo
#: evita re-descargas en re-evaluaciones).
FILING_XML_CACHE_TTL_SECONDS = 3600
#: Tope de filings que un escaneo live descarga (antes sin tope efectivo en
#: la ruta: limit <= 50 -> hasta ~15 s por filing, ~12 min de peticion).
MAX_LIVE_SCAN_FILINGS = 20
# A hard waiter budget for the whole network phase, including issuer lookup and
# listing. Synchronous provider calls can outlive a waiter; at most two workers
# exist and an over-budget worker starts no further provider operations.
LIVE_SCAN_BUDGET_SECONDS = 20.0
LIVE_SCAN_WORKERS = 2
LIVE_SCAN_NEGATIVE_TTL_SECONDS = 60.0
LIVE_SCAN_SUCCESS_TTL_SECONDS = 15.0
LIVE_SCAN_CACHE_LIMIT = 64
PERSISTED_TX_LIMIT = 500

logger = logging.getLogger(__name__)

_xml_cache: dict[str, tuple[float, str]] = {}
_xml_cache_fetched_at: dict[str, str] = {}


def _cached_filing_xml(filing: dict, client=None) -> tuple[str, str | None]:
    """XML del filing con caché TTL por accession + timeout acotado.

    Devuelve ``(xml, cached_fetched_at)``. ``cached_fetched_at`` es None en
    descarga fresca. Nunca lanza por la caché: ante cualquier duda se
    descarga de nuevo.
    """
    accession = str(filing.get("accession_number") or filing.get("document_url") or "")
    now = time.time()
    # nosemgrep: gerarai-broad-except-pass -- cache en memoria best-effort; el fetch real continua
    try:
        expires, xml_text = _xml_cache.get(accession, (0.0, ""))
        if xml_text and expires > now:
            return xml_text, _xml_cache_fetched_at.get(accession)
    except Exception:  # noqa: BLE001 — la caché nunca rompe el fetch
        pass
    owned_client = None
    try:
        if client is None:
            import httpx as _httpx

            owned_client = _httpx.Client(
                timeout=FILING_FETCH_TIMEOUT_SECONDS,
                headers=form4_connector.default_headers(),
            )
            xml_text = form4_connector.fetch_filing_xml(
                filing["document_url"], client=owned_client
            )
        else:
            xml_text = form4_connector.fetch_filing_xml(
                filing["document_url"], client=client
            )
    finally:
        if owned_client is not None:
            owned_client.close()
    # nosemgrep: gerarai-broad-except-pass -- cache en memoria best-effort; el fetch real continua
    try:
        _xml_cache[accession] = (now + FILING_XML_CACHE_TTL_SECONDS, xml_text)
        _xml_cache_fetched_at[accession] = datetime.now(UTC).isoformat()
    except Exception:  # noqa: BLE001 — best-effort
        pass
    return xml_text, None


def clear_filing_xml_cache() -> None:
    """Helper de tests: vacía la caché de filings."""
    _xml_cache.clear()
    _xml_cache_fetched_at.clear()



def _parse_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _to_float(value: Any) -> float | None:
    """Parse a numeric field that may arrive as str/None/garbage from Form 4 XML."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _is_c_suite(tx: dict) -> bool:
    return _is_ceo(tx) or _is_cfo(tx)


# Matched against the WHOLE title as words, never as a substring: "president"
# is a substring of "Vice President, Human Resources", so a VP of HR was
# reported as the CEO buying, and the alert named the wrong person.
_CEO_TITLE_PATTERNS = (
    r"\bchief\s+executive(\s+officer)?\b",
    r"\bceo\b",
    r"\bpresident\s+and\s+chief\s+executive\b",
    r"\bpresident\s*,?\s+chief\s+executive\b",
    r"\bchairman\s+and\s+ceo\b",
    r"\bchair\s+and\s+ceo\b",
)
_CFO_TITLE_PATTERNS = (
    r"\bchief\s+financial(\s+officer)?\b",
    r"\bcfo\b",
    r"\bvice\s+president\s+and\s+cfo\b",
    r"\bpresident\s*,?\s+chief\s+financial\s+officer\b",
)
# A title that marks the holder as NOT the top officer, and that can appear
# ALONGSIDE a real top-officer marker ("Vice President and CFO"), so the veto
# below only applies when no explicit marker is present.
_NOT_TOP_OFFICER = re.compile(r"\b(vice\s+president|vp|deputy|assistant|associate)\b")
# An explicit statement that this person IS the top officer.
_TOP_OFFICER_MARKER = re.compile(
    r"\b(chief|ceo|cfo|coo|cio|cpres|chairman|chair)\b"
)


def _title_matches(tx: dict, patterns: tuple[str, ...]) -> bool:
    title = str(tx.get("officer_title") or "").lower()
    role = str(tx.get("role") or "").lower()
    if not title and not role:
        return False
    # Only a DIRECTOR/OFFICER can be C-suite by title; a plain shareholder is
    # not promoted by the word "president" appearing anywhere.
    if role and "director" not in role and "officer" not in role:
        return False
    haystack = f"{title} {role}"
    if not any(re.search(pattern, haystack) for pattern in patterns):
        return False
    # "Vice President, Finance" also contains "president", so without this the
    # substring match would promote a VP. But "Vice President and CFO" names
    # the office explicitly and must survive.
    if _NOT_TOP_OFFICER.search(title) and not _TOP_OFFICER_MARKER.search(title):
        return False
    return True


def _is_ceo(tx: dict) -> bool:
    return _title_matches(tx, _CEO_TITLE_PATTERNS)


def _is_cfo(tx: dict) -> bool:
    return _title_matches(tx, _CFO_TITLE_PATTERNS)


def open_market_buys(transactions: list[dict]) -> list[dict]:
    """Compras de acciones por codigo P + adquirida (mercado abierto O privadas).

    Derivative rows are not share buys: a convertible note reported with
    code P (Vodafone/ASTS) is financing, not an insider buying stock, and
    its amount field is principal, not shares.
    """
    return [
        tx for tx in transactions
        if form4_connector.is_open_market_buy(tx) and not tx.get("is_derivative")
    ]


def _sane_amount(tx: dict) -> float | None:
    """Transaction amount, or None when the stored money is a units error."""
    amount = _to_float(tx.get("value"))
    price = _to_float(tx.get("price"))
    if amount is not None and amount > 1_000_000_000_000:
        return None
    if price is not None and price > 2_000_000:
        return None
    return amount


def _group_buys(buys: list[dict]) -> list[dict]:
    """Aggregate tranches of one purchase: same filing, insider and date.

    A Form 4 splits one decision across ownership buckets (direct, entity,
    spouse): Cisneros/ASTS 2026-11-20 is 21,250 + 21,250 + 1,064 shares =
    $1,025,400.80 in one filing, but no single line clears the big-buy
    threshold, so per-line detection hid it. Amount/shares are only
    complete when every tranche reports them.
    """
    groups: dict[tuple, dict] = {}
    order: list[tuple] = []
    for tx in buys:
        key = (
            str(tx.get("ticker") or "").upper(),
            tx.get("insider_cik") or tx.get("insider"),
            str(tx.get("date") or ""),
            str(tx.get("accession_number") or ""),
        )
        group = groups.get(key)
        if group is None:
            group = dict(tx)
            group["_tranches"] = 0
            group["_shares"] = 0.0
            group["_shares_complete"] = True
            group["_value"] = 0.0
            group["_value_complete"] = True
            groups[key] = group
            order.append(key)
        group["_tranches"] += 1
        shares = _to_float(tx.get("shares"))
        if shares is None:
            group["_shares_complete"] = False
        else:
            group["_shares"] += shares
        amount = _sane_amount(tx)
        if amount is None:
            group["_value_complete"] = False
        else:
            group["_value"] += amount
    grouped = []
    for key in order:
        group = groups[key]
        tranches = group.pop("_tranches")
        shares = group.pop("_shares") if group.pop("_shares_complete") else None
        value = group.pop("_value") if group.pop("_value_complete") else None
        group["tranches"] = tranches
        group["shares"] = shares
        group["value"] = value
        group["price"] = (value / shares) if value is not None and shares else None
        grouped.append(group)
    return grouped


def _es_number(value: float, digits: int = 0) -> str:
    """Importe en formato es-ES (1.025.401 / 12,50): el detail se pinta tal
    cual en la UI en castellano, no con separadores en-US."""
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def detect_signals(transactions: list[dict]) -> list[dict]:
    """Detecta cluster_buy, c_suite_buy y big_buy sobre transacciones Form 4.

    Tranches of one filing/insider/date aggregate before thresholds, only
    buys within SIGNAL_RECENCY_DAYS of the newest transaction in the sample
    signal, and the result is newest first.
    """
    buys = _group_buys(open_market_buys(transactions))
    dated_all = [_parse_date(tx.get("date")) for tx in transactions]
    dated_all = [d for d in dated_all if d is not None]
    cutoff = None
    if dated_all:
        from datetime import timedelta

        cutoff = max(dated_all) - timedelta(days=SIGNAL_RECENCY_DAYS)
    recent = [
        tx for tx in buys
        if cutoff is None or (_parse_date(tx.get("date")) or cutoff) >= cutoff
    ]
    signals: list[dict] = []

    for tx in recent:
        amount = _sane_amount(tx)
        if amount is not None and amount > BIG_BUY_THRESHOLD_USD:
            signals.append(
                {
                    "signal": "big_buy",
                    "ticker": tx.get("ticker"),
                    "issuer_name": tx.get("issuer_name"),
                    "insider": tx.get("insider"),
                    "role": tx.get("role"),
                    "officer_title": tx.get("officer_title"),
                    "date": tx.get("date"),
                    "shares": tx.get("shares"),
                    "price": tx.get("price"),
                    "value": amount,
                    "tranches": tx.get("tranches", 1),
                    "accession_number": tx.get("accession_number"),
                    "tx_line": tx.get("tx_line"),
                    "source_url": tx.get("source_url"),
                    "form": tx.get("form"),
                    "multi_reporter": tx.get("multi_reporter", False),
                    "detail": (
                        f"{tx.get('insider')} compra {_es_number(amount)} $ "
                        f"({_es_number(tx.get('shares'))} acc. a {_es_number(tx.get('price'), 2)} $)"
                        if tx.get("shares") is not None and tx.get("price") is not None
                        else f"{tx.get('insider')} compra {_es_number(amount)} $"
                    ),
                }
            )
        if _is_c_suite(tx):
            who = "CEO" if _is_ceo(tx) else ("CFO" if _is_cfo(tx) else "C-suite")
            signals.append(
                {
                    "signal": "c_suite_buy",
                    "ticker": tx.get("ticker"),
                    "issuer_name": tx.get("issuer_name"),
                    "insider": tx.get("insider"),
                    "role": tx.get("role"),
                    "officer_title": tx.get("officer_title"),
                    "date": tx.get("date"),
                    "shares": tx.get("shares"),
                    "price": tx.get("price"),
                    "value": amount,
                    "tranches": tx.get("tranches", 1),
                    "accession_number": tx.get("accession_number"),
                    "tx_line": tx.get("tx_line"),
                    "source_url": tx.get("source_url"),
                    "form": tx.get("form"),
                    "multi_reporter": tx.get("multi_reporter", False),
                    "detail": f"{who} {tx.get('insider')} compra (código P: mercado abierto o privado)",
                }
            )

    # Cluster: por ticker, >=3 insiders distintos comprando en 30 dias.
    # The LATEST qualifying window signals; the earliest one is history.
    by_ticker: dict[str, list[dict]] = {}
    for tx in recent:
        if tx.get("ticker"):
            by_ticker.setdefault(str(tx["ticker"]).upper(), []).append(tx)
    for ticker, items in by_ticker.items():
        dated = [(_parse_date(tx.get("date")), tx) for tx in items]
        dated = [(d, tx) for d, tx in dated if d is not None]
        dated.sort(key=lambda pair: pair[0])
        if len({tx.get("insider_cik") or tx.get("insider") for _, tx in dated}) < CLUSTER_MIN_INSIDERS:
            continue
        best = None
        for start in range(len(dated)):
            window = [
                tx for d, tx in dated
                if 0 <= (d - dated[start][0]).days <= CLUSTER_WINDOW_DAYS
            ]
            insiders = {tx.get("insider_cik") or tx.get("insider") for tx in window}
            if len(insiders) >= CLUSTER_MIN_INSIDERS:
                best = (dated[start][0], window, insiders)
        if best is None:
            continue
        window_start, window, insiders = best
        values = [_sane_amount(tx) for tx in window]
        missing = sum(value is None for value in values)
        subtotal = sum(value for value in values if value is not None)
        known_total = subtotal if missing < len(window) and math.isfinite(subtotal) else None
        total = known_total if not missing else None
        amount_note = (
            "importe total sin datos: compras sin importe verificable"
            if known_total is None else
            f"{_es_number(known_total)} $ como mínimo; {missing} de {len(window)} compras sin importe"
            if missing else f"{_es_number(known_total)} $"
        )
        signals.append(
            {
                "signal": "cluster_buy",
                "ticker": ticker,
                "issuer_name": next(
                    (tx.get("issuer_name") for tx in items if tx.get("issuer_name")), None
                ),
                "insiders": sorted(insiders),
                "insider_count": len(insiders),
                "window_days": CLUSTER_WINDOW_DAYS,
                "window_start": window_start.isoformat(),
                # La fecha de la señal es la ÚLTIMA compra de la ventana:
                # fecharla por el inicio la hacía parecer hasta 30 días más
                # antigua y contaminaba la frescura declarada del feed.
                "window_end": max(d for d, _ in window).isoformat(),
                "date": max(d for d, _ in window).isoformat(),
                "buy_count": len(window),
                "total_value": total,
                "known_total_value": known_total,
                "window_value_missing": missing,
                "detail": (
                    f"{len(insiders)} insiders compran {ticker} "
                    f"en {CLUSTER_WINDOW_DAYS} días ({amount_note})"
                ),
            }
        )

    signals.sort(
        key=lambda s: (
            str(s.get("date") or s.get("window_start") or ""),
            float(s.get("value") or s.get("total_value") or 0),
        ),
        reverse=True,
    )
    return signals


def _persisted_row_to_tx(row, record, ticker: str, accession: str, line_index: int) -> dict:
    """Fila persistida -> dict de transaccion (misma forma que el parser live).

    Compartido por el fallback por filing y por la lectura persistida por
    ticker: detect_signals/open_market_buys ven exactamente la misma forma.
    """
    return {
        "ticker": row.issuer_ticker or ticker,
        "insider": row.insider,
        "insider_cik": row.insider_cik,
        "role": row.role,
        "officer_title": row.officer_title,
        "multi_reporter": bool(row.multi_reporter),
        "attribution": row.attribution,
        "type": row.code,
        "acquired_disposed": row.acquired_disposed,
        "shares": row.shares,
        **transaction_money(row, row.form or record.form),
        "date": row.tx_date or record.filing_date,
        "is_derivative": bool(row.is_derivative),
        "accession_number": accession,
        "tx_line": line_index,
        "filing_date": record.filing_date,
        "source_url": row.source_url or record.source_url,
        "form": row.form or record.form,
        "from_persisted": True,
    }


def _persisted_ticker_transactions(
    db, tenant_id: int | None, ticker: str, limit: int = PERSISTED_TX_LIMIT, *, cik: str | None = None
) -> tuple[list[dict], str | None, int]:
    """Read a bounded persisted sample, never represented as complete coverage."""
    if db is None or not ticker:
        return [], None, 0
    tenant_id = tenant_id if tenant_id is not None else db.info.get("tenant_id")
    from sqlalchemy import func, select

    from app.models.entities import InsiderFiling, InsiderTransaction

    def _tenant_filters(column) -> list:
        return [] if tenant_id is None else [column == tenant_id]

    stmt = (
        select(InsiderTransaction, InsiderFiling)
        .join(InsiderFiling, InsiderTransaction.filing_id == InsiderFiling.id)
        .where(
            *_tenant_filters(InsiderTransaction.tenant_id),
            *_tenant_filters(InsiderFiling.tenant_id),
            InsiderTransaction.issuer_ticker == ticker,
            InsiderFiling.status == "parsed",
            InsiderFiling.form.in_(form4_connector.FORM4_FAMILY),
        )
        .order_by(InsiderFiling.filing_date.desc().nullslast(), InsiderFiling.id.desc(), InsiderTransaction.id)
        .limit(max(1, limit))
    )
    if cik is not None:
        bare = cik.lstrip("0") or "0"
        # SEC CIKs can be stored with or without left padding. Keep the
        # predicate portable and don't cast unknown issuer strings.
        accepted = [bare.zfill(n) for n in range(len(bare), 11)]
        stmt = stmt.where(func.trim(InsiderFiling.issuer_cik).in_(accepted))
    rows = db.execute(stmt).all()
    transactions: list[dict] = []
    accessions: set[str] = set()
    latest: str | None = None
    for line_index, (row, record) in enumerate(rows):
        accession = str(row.accession_number or "")
        transactions.append(
            _persisted_row_to_tx(row, record, ticker, accession, line_index)
        )
        if accession:
            accessions.add(accession)
        filing_date = str(record.filing_date) if record.filing_date else None
        if filing_date and (latest is None or filing_date > latest):
            latest = filing_date
    return transactions, latest, len(accessions)


def _persisted_filing_transactions(
    db, accession: str, tenant_id: int | None, ticker: str, filing: dict
) -> tuple[list[dict], str | None] | None:
    """Transacciones ya persistidas de un filing (Form 4/4-A son inmutables).

    Devuelve ``(transacciones, filing_date)`` o ``None`` si ese accession no
    esta persistido. Se usa SOLO cuando la lectura live del XML falla (la IP
    de salida puede estar baneada por la SEC): los datos son los mismos que
    se leyeron de EDGAR en su dia, y el resultado lo declara.
    """
    if db is None or not accession:
        return None
    try:
        from sqlalchemy import select

        from app.models.entities import InsiderFiling, InsiderTransaction

        # Sin tenant explicito se confia en el alcance de la sesion (igual que
        # la ruta /filings): la fila persistida es la misma que esa pantalla lista.
        def _tenant_filters(column) -> list:
            return [] if tenant_id is None else [column == tenant_id]

        record = db.scalar(
            select(InsiderFiling).where(
                *_tenant_filters(InsiderFiling.tenant_id),
                InsiderFiling.accession_number == accession,
            )
        )
        if record is None:
            return None
        rows = db.scalars(
            select(InsiderTransaction)
            .where(
                *_tenant_filters(InsiderTransaction.tenant_id),
                InsiderTransaction.filing_id == record.id,
            )
            .order_by(InsiderTransaction.id)
        ).all()
        transactions: list[dict] = [
            _persisted_row_to_tx(row, record, ticker, accession, line_index)
            for line_index, row in enumerate(rows)
        ]
        return transactions, (str(record.filing_date) if record.filing_date else None)
    except Exception:  # noqa: BLE001 - el fallback nunca rompe la lectura
        return None


_live_pool = ThreadPoolExecutor(max_workers=LIVE_SCAN_WORKERS, thread_name_prefix="insider-live")
_live_slots = BoundedSemaphore(LIVE_SCAN_WORKERS)
_live_lock = Lock()
_live_inflight: dict[tuple, Future] = {}
_live_cache: OrderedDict[tuple, tuple[float, tuple | Exception]] = OrderedDict()


def _collect_live_filings(wanted, cik, entity_name, exchange, limit, client, fetcher, deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError("live_scan_budget")
    resolved_cik = cik or (
        _cik_for_ticker(wanted, client, entity_name=entity_name, exchange=exchange)
        if entity_name else _cik_for_ticker(wanted, client)
    )
    if not resolved_cik:
        return None, [], False
    if time.monotonic() >= deadline:
        raise TimeoutError("live_scan_budget")
    filings = form4_connector.recent_form4_filings(resolved_cik, limit=limit, client=client)[:limit]
    fetched = []
    budget_exceeded = False
    for filing in filings:
        if time.monotonic() >= deadline:
            budget_exceeded = True
            fetched.append((filing, None, None, TimeoutError("live_scan_budget"), None))
            continue
        try:
            if fetcher is not None:
                xml_text = fetcher(filing)
                source_at = datetime.now(UTC)
            else:
                xml_text, cached_at = _cached_filing_xml(filing, client=client)
                source_at = datetime.fromisoformat(cached_at) if cached_at else datetime.now(UTC)
            if time.monotonic() >= deadline:
                raise TimeoutError("live_scan_budget")
            parsed = form4_connector.parse_form4_xml(xml_text)
            fetched.append((filing, xml_text, parsed, None, source_at))
        except Exception as exc:  # noqa: BLE001 - best-effort por filing
            budget_exceeded |= isinstance(exc, TimeoutError) and str(exc) == "live_scan_budget"
            fetched.append((filing, None, None, exc, None))
    return resolved_cik, fetched, budget_exceeded


def _forget_live_scan(key, future):
    try:
        outcome = future.result()
        cik, fetched, expired = outcome
        negative = not cik or not fetched or expired or any(item[3] is not None for item in fetched)
    except Exception as exc:  # noqa: BLE001 - represent failed public reads in the cache
        outcome = exc
        negative = True
    ttl = LIVE_SCAN_NEGATIVE_TTL_SECONDS if negative else LIVE_SCAN_SUCCESS_TTL_SECONDS
    with _live_lock:
        _live_cache[key] = (time.monotonic() + ttl, outcome)
        _live_cache.move_to_end(key)
        while len(_live_cache) > LIVE_SCAN_CACHE_LIMIT:
            _live_cache.popitem(last=False)
        _live_inflight.pop(key, None)
        _live_slots.release()


def _read_live_filings(wanted, cik, entity_name, exchange, limit, client, fetcher):
    deadline = time.monotonic() + LIVE_SCAN_BUDGET_SECONDS
    # Injection is test/worker-only. Bound waiters but do not cache injected
    # results or let one caller override the real provider for another.
    cacheable = client is None and fetcher is None
    key = (wanted, cik, entity_name, exchange, limit)
    if not cacheable:
        key += (object(),)
    started = False
    with _live_lock:
        cached = _live_cache.get(key) if cacheable else None
        if cached and cached[0] > time.monotonic():
            outcome = cached[1]
            if isinstance(outcome, Exception):
                raise outcome
            return deepcopy(outcome)
        future = _live_inflight.get(key)
        if future is None:
            if not _live_slots.acquire(blocking=False):
                raise TimeoutError("live_scan_busy")
            try:
                future = _live_pool.submit(_collect_live_filings, wanted, cik, entity_name, exchange, limit, client, fetcher, deadline)
            except BaseException:
                _live_slots.release()
                raise
            _live_inflight[key] = future
            started = True
    if started:
        def finish(done):
            if cacheable:
                _forget_live_scan(key, done)
            else:
                with _live_lock:
                    _live_inflight.pop(key, None)
                    _live_slots.release()
        future.add_done_callback(finish)
    # Timeout covers CIK resolution, filing inventory and all documents, even
    # a provider call that fails to honor its transport timeout. Session state
    # is never submitted to the shared worker or cached with its results.
    return deepcopy(future.result(timeout=max(0, deadline - time.monotonic())))


def get_signals_for_ticker(
    ticker: str,
    *,
    cik: str | None = None,
    entity_name: str | None = None,
    exchange: str | None = None,
    limit: int = 20,
    client=None,
    fetcher: Callable[..., list[dict]] | None = None,
    db=None,
    tenant_id: int | None = None,
    live_scan: bool = True,
) -> dict:
    """Read the saved sample for public requests unless live scanning is requested."""
    wanted = ticker.strip().upper()
    if cik:
        cik = cik.strip()
        if cik.isascii() and cik.isdecimal():
            cik = cik.zfill(10)
    limit = max(1, min(int(limit), MAX_LIVE_SCAN_FILINGS))
    try:
        if db is not None and hasattr(db, "in_transaction"):
            release_read_transaction(db)
        if not live_scan:
            try:
                persisted_txs, latest_filing_date, filings_count = _persisted_ticker_transactions(db, tenant_id, wanted, cik=cik)
            finally:
                if db is not None and hasattr(db, "in_transaction"):
                    release_read_transaction(db)
            if not persisted_txs:
                return {"ticker": wanted, "cik": cik, "status": "unavailable", "source": "persisted",
                        "reason": "no_persisted_data", "coverage_ratio": None, "signals": []}
            return {
                "ticker": wanted, "cik": cik, "status": "partial", "source": "persisted",
                "coverage_ratio": None,
                "buy_count": len(open_market_buys(persisted_txs)),
                "signals": detect_signals(persisted_txs), "fetched_at": None,
                "sample_filings": filings_count, "sample_transactions": len(persisted_txs),
                "latest_persisted_filing_date": latest_filing_date,
                "provenance": provenance(
                    "SEC EDGAR", SourceKind.OFFICIAL, coverage=Coverage.PARTIAL,
                    note="Muestra de transacciones guardadas; cobertura completa no verificada. Sin descarga en vivo.",
                ),
            }
        source = "live"
        resolved_cik, fetched, budget_exceeded = _read_live_filings(wanted, cik, entity_name, exchange, limit, client, fetcher)
        if not resolved_cik:
            return {"ticker": wanted, "status": "unavailable",
                    "reason": "not a US SEC filer", "signals": []}
        transactions: list[dict] = []
        errors: list[str] = []
        persist_errors: list[str] = []
        failure_reasons: list[str] = []
        persisted_dates: list[str] = []
        persisted_count = 0
        # Fase 2: BD (persistencia y copia persistida), sin red.
        for filing, xml_text, parsed, fetch_exc, _source_at in fetched:
            try:
                if fetch_exc is not None:
                    raise fetch_exc
                if parsed is None or xml_text is None:
                    raise ValueError("filing sin contenido")
                if db is not None:
                    # Persistencia durable idempotente (PR-2). Nunca rompe la lectura.
                    try:
                        from app.services import insider_persistence

                        insider_persistence.persist_filing(
                            db, filing, parsed, xml_text=xml_text, tenant_id=tenant_id
                        )
                    except Exception as persist_exc:  # noqa: BLE001
                        # Un fallo de ESCRITURA no es un fallo de lectura. Sin el
                        # rollback la sesion queda en PendingRollback y ninguna
                        # fila posterior se guarda; ademas el fallo se contaba
                        # como parseo y el resultado decia "0 de N leidos"
                        # aunque todas las senales se hubieran leido.
                        try:
                            db.rollback()
                        except Exception:  # noqa: BLE001 - la lectura sigue
                            pass
                        persist_errors.append(
                            f"{filing.get('accession_number')}: persist "
                            f"{type(persist_exc).__name__}"
                        )
                        logger.warning(
                            "insider persist %s failed: %s",
                            filing.get("accession_number"),
                            redact_secrets(str(persist_exc))[:200],
                        )
                for line_index, tx in enumerate(parsed.get("transactions", [])):
                    tx.setdefault("ticker", wanted)
                    tx["accession_number"] = filing.get("accession_number")
                    # Ordinal de fila dentro del filing: dos lotes del mismo
                    # insider en la misma fecha y el mismo fichero son dos
                    # transacciones distintas y su identidad debe distinguirlas.
                    tx["tx_line"] = line_index
                    tx["filing_date"] = filing.get("filing_date")
                    tx["source_url"] = filing.get("document_url")
                    tx["form"] = filing.get("form")
                    if not tx.get("date"):
                        tx["date"] = filing.get("filing_date")
                transactions.extend(parsed.get("transactions", []))
            except Exception as exc:  # noqa: BLE001 — best-effort por filing
                # Lectura live fallida: si el filing ya esta persistido (inmutable)
                # se usa esa copia y se declara; solo sin copia es un error.
                fallback = _persisted_filing_transactions(
                    db, str(filing.get("accession_number") or ""), tenant_id, wanted, filing
                )
                if fallback is not None:
                    persisted_txs, persisted_filing_date = fallback
                    transactions.extend(persisted_txs)
                    persisted_count += 1
                    if persisted_filing_date:
                        persisted_dates.append(persisted_filing_date)
                    continue
                # Detalle completo (tipo + texto redactado) al log del backend;
                # la respuesta solo lleva codigos estables (public_reason):
                # texto de excepcion al cliente = py/stack-trace-exposure (F30).
                logger.warning(
                    "insider filing %s: %s: %s",
                    filing.get("accession_number"), type(exc).__name__,
                    redact_secrets(str(exc))[:200],
                )
                errors.append(f"{filing.get('accession_number')}: {public_reason(exc)}")
                failure_reasons.append(public_reason(exc))
        signals = detect_signals(transactions)
        # Fecha real de descarga de la respuesta: la del filing MAS VIEJO usado
        # (politica explicita al mezclar: la respuesta es tan fresca como su
        # componente menos fresco). Si ningun filing se pudo leer, None: no hay
        # dato y no se finge una descarga.
        source_times = [s for (_f, x, _p, e, s) in fetched if e is None and x is not None and s is not None]
        fetch_time = min(source_times) if source_times else None
        parse_error_count = len(errors)
        scanned = len(fetched)
        parsed_ok = scanned - parse_error_count
        # `status` is what the endpoint's consumers read, and it was hardcoded
        # to "ok": with 20 filings all failing to fetch, the response said "ok"
        # with `signals: []` and `buy_count: 0`, which reads as "no insider
        # activity" when the truth is "nothing could be read". The user then
        # skips a company on a false all-clear.
        if parse_error_count and parsed_ok == 0:
            status = "degraded"
        elif parse_error_count or persist_errors:
            status = "partial"
        else:
            status = "ok"
        result: dict = {
            "ticker": wanted,
            "cik": resolved_cik,
            "status": status,
            "source": source,
            "live_scan_budget_exceeded": budget_exceeded,
            "filings_scanned": scanned,
            "filings_parsed": parsed_ok,
            "filings_failed": parse_error_count,
            "coverage_ratio": (parsed_ok / scanned) if scanned else None,
            "buy_count": len(open_market_buys(transactions)),
            "signals": signals,
            "parse_error_count": parse_error_count,
            "fetched_at": fetch_time.isoformat() if fetch_time else None,
            "provenance": provenance(
                "SEC EDGAR",
                SourceKind.OFFICIAL,
                fetched_at=fetch_time,
                source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={resolved_cik}&type=4",
                coverage=Coverage.PARTIAL if errors or persist_errors else Coverage.OK,
                note=(
                    "Form 4 XML; codigo P = mercado abierto o privado. "
                    f"{parse_error_count} filing(s) con error de red/parse de "
                    f"{scanned} escaneados."
                ),
            ),
        }
        if status == "degraded" and failure_reasons and len(set(failure_reasons)) == 1:
            # Todos los filings fallaron por la misma causa (p. ej. 403 de la
            # SEC a la IP del servidor): se declara en vez de dejar solo el
            # recuento, que no dice por que no se pudo leer ninguno.
            result["reason"] = failure_reasons[0]
        if persisted_count:
            latest = max(persisted_dates) if persisted_dates else None
            result["filings_from_persisted"] = persisted_count
            result["latest_persisted_filing_date"] = latest
            result["source_note"] = (
                f"{persisted_count} de {scanned} filing(s) desde filings persistidos "
                f"(ultimo filing: {latest or 's/d'}); la lectura live de EDGAR fallo."
            )
            result["provenance"]["note"] = (
                str(result["provenance"].get("note") or "") + " " + result["source_note"]
            ).strip()
        if persist_errors:
            result["persist_error_count"] = len(persist_errors)
            result["persist_errors"] = persist_errors
            result["warnings"] = [
                f"{len(persist_errors)} de {scanned} filing(s) se leyeron pero no se "
                "pudieron guardar en el historico; las senales de esta respuesta "
                "incluyen la lectura en vivo."
            ]
            result["provenance"]["note"] = (
                str(result["provenance"].get("note") or "")
                + f" {len(persist_errors)} filing(s) sin persistir."
            ).strip()
        if errors:
            result["filing_errors"] = errors
            # Diagnostico al log del backend (tipo + texto ya redactado, sin
            # secretos): un 403/429 de la SEC era invisible fuera de la
            # respuesta y dificultaba distinguir bloqueo de parseo.
            logger.warning(
                "insider live scan %s: %d filing error(s), status=%s, reasons=%s: %s",
                wanted, len(errors), status, sorted(set(failure_reasons)), errors,
            )
        return result
    except Exception as exc:  # noqa: BLE001 — el endpoint nunca debe romper
        reason = public_reason(exc)
        logger.warning(
            "insider live scan %s: fallo global (%s: %s), reason=%s",
            wanted, type(exc).__name__, redact_secrets(str(exc))[:200], reason,
        )
        return {"ticker": wanted, "status": "degraded",
                "source": "live" if live_scan else "persisted", "coverage_ratio": None,
                "live_scan_budget_exceeded": live_scan and isinstance(exc, TimeoutError),
                "reason": reason, "signals": []}


def public_reason(exc: BaseException) -> str:
    """Codigo estable y sin datos internos para la vista: nunca el nombre de la
    excepcion ni su texto (F30). SEC veta IPs de datacenter con 403."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status == 403:
        return "sec_bloquea_datacenter"
    if status == 429:
        return "sec_limita_peticiones"
    return "fuente_no_disponible"


# company_tickers.json son ~2 MB y se descarga una vez por ticker resuelto.
# resolve_ciks lo llama en bucle sobre la watchlist, asi que una watchlist de 40
# tickers son 40 descargas de 2 MB a sec.gov en una pasada: ademas de lento, es
# exactamente el patron que hace que la SEC limite o banee la IP de salida
# (fair-access). El mapeo se cachea por proceso; solo se invalida al reiniciar
# el worker, y para CIK de emisores es un dato estable.
_CIK_MAP_CACHE: dict[str, str] | None = None
# Razón social SEC por CIK (mismo company_tickers.json): hace falta para
# contrastar identidad antes de escribir un CIK en una ficha sin bolsa.
_CIK_TITLE_CACHE: dict[str, str] = {}
_CIK_MAP_TTL_SECONDS = 6 * 60 * 60
_CIK_MAP_LOADED_AT: float = 0.0


def _load_cik_map(client=None) -> dict[str, str]:
    """ticker en MAYUSCULAS -> CIK de 10 digitos, cacheado por proceso."""
    global _CIK_MAP_CACHE, _CIK_MAP_LOADED_AT, _CIK_TITLE_CACHE
    import time

    now = time.monotonic()
    if (
        _CIK_MAP_CACHE is not None
        and now - _CIK_MAP_LOADED_AT < _CIK_MAP_TTL_SECONDS
    ):
        return _CIK_MAP_CACHE

    import httpx as _httpx

    url = "https://www.sec.gov/files/company_tickers.json"
    headers = form4_connector.default_headers()
    if client is not None:
        response = client.get(url, headers=headers)
    else:
        with _httpx.Client(timeout=30, headers=headers) as owned:
            response = owned.get(url)
    response.raise_for_status()

    mapping: dict[str, str] = {}
    titles: dict[str, str] = {}
    for entry in response.json().values():
        if isinstance(entry, dict):
            symbol = str(entry.get("ticker", "")).upper()
            cik = entry.get("cik_str")
            if symbol and cik is not None:
                padded = str(cik).zfill(10)
                mapping.setdefault(symbol, padded)
                title = str(entry.get("title") or "").strip()
                if title:
                    titles.setdefault(padded, title)
    _CIK_MAP_CACHE = mapping
    _CIK_TITLE_CACHE = titles
    _CIK_MAP_LOADED_AT = now
    return mapping


def _cik_for_ticker(
    ticker: str, client=None, entity_name: str | None = None, exchange: str | None = None
) -> str | None:
    """Resuelve el CIK via company_tickers.json (inyectable en tests).

    Exacto primero; si no, comparación sin separadores de clase con match
    único (BRK.B del master == BRK-B de EDGAR), nunca un CIK ambiguo.
    Misma política que SECClient.cik_for_ticker: el contraste de razón social
    solo aplica a fichas NO-US cuyo nombre aporta identidad distinta del
    ticker (PRM de PRIM -> Perimeter devuelve None); una ficha US, o sin
    identidad en el nombre, resuelve como antes. Fail closed.
    """
    from app.services.sec_ticker import match_cik

    cik = match_cik(_load_cik_map(client=client).items(), ticker)
    name = (entity_name or "").strip()
    if cik is None or not name:
        return cik
    from app.services.company_identity_verification import (
        is_foreign_listing,
        name_carries_identity,
        sec_name_related_to_card,
    )

    if not is_foreign_listing(exchange) or not name_carries_identity(name, ticker):
        return cik
    title = _CIK_TITLE_CACHE.get(cik, "")
    if not title:
        return None
    return cik if sec_name_related_to_card(title, name) else None


def _cik_for_ticker_named(ticker: str, name: str, client=None) -> str | None:
    """CIK por ticker SOLO si la razón social del registro SEC casa con ``name``.

    Fichas SIN bolsa declarada: sin mercado no se presume que el ticker de
    EDGAR (símbolo de EE. UU.) sea el emisor de la ficha, y ese CIK quedaría
    escrito en la ficha, donde la ingesta SEC y la tesis lo darían por bueno.
    Misma regla compartida (``names_compatible``): sin título que contrastar
    o nombre incompatible no hay CIK (fail closed).
    """
    from app.services.company_identity_verification import names_compatible

    cik = _cik_for_ticker(ticker, client)
    if not cik:
        return None
    title = _CIK_TITLE_CACHE.get(str(cik).zfill(10), "")
    if not title or not names_compatible(title, name or ""):
        return None
    return cik


# ---------------- Enganche minimo Telegram (nunca rompe) ----------------


def insider_buy_alert_text(ticker: str, signals: list[dict]) -> str:
    buys = [s for s in signals if s.get("signal") in {"cluster_buy", "c_suite_buy", "big_buy"}]
    lines = [f"Insider buy — {ticker.upper()}: {len(buys)} señal(es)"]
    for sig in buys[:5]:
        lines.append(f"• [{sig['signal']}] {sig.get('detail', '')}")
    return "\n".join(lines)[:4000]


def maybe_notify_insider_buy(
    ticker: str,
    signals: list[dict],
    *,
    notifier: Callable[[dict], dict] | None = None,
) -> dict:
    """Alerta Telegram 'insider buy' detras de INSIDER_ALERTS_ENABLED. Nunca lanza.

    Sin notifier inyectado usa NotificationService._dispatch_telegram con un
    payload minimo (sin DB). Si Telegram no esta configurado o el flag esta
    apagado -> {"status": "skipped", ...}.
    """
    try:
        settings = get_settings()
        if not getattr(settings, "insider_alerts_enabled", False):
            return {"status": "skipped", "reason": "insider alerts disabled"}
        buys = [s for s in signals if s.get("signal") in {"cluster_buy", "c_suite_buy", "big_buy"}]
        if not buys:
            return {"status": "skipped", "reason": "no buy signals"}
        text = insider_buy_alert_text(ticker, buys)
        payload = {
            "severity": "high",
            "title": f"Insider buy — {ticker.upper()}",
            "message": text,
            "company_id": ticker.upper(),
            "alert_id": f"insider-{ticker.upper()}",
        }
        if notifier is not None:
            return dict(notifier(payload))
        return {"status": "skipped", "reason": "Usa el outbox con suscripción y chat verificado"}
    except Exception as exc:  # noqa: BLE001 — notificar jamas rompe el flujo
        logger.warning(
            "insider notify %s fallo: %s: %s",
            ticker, type(exc).__name__, redact_secrets(str(exc))[:200],
        )
        return {"status": "skipped", "reason": public_reason(exc)}
