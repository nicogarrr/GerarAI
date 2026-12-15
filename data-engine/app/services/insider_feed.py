"""Feed insider agregado: operaciones Form 4 persistidas de todos los emisores.

Lee SOLO lo ya persistido (insider_filings / insider_transactions): sin red,
sin depender del ban de IP de la SEC. Reutiliza ``detect_signals`` para
clusters y compras de CEO/CFO, de modo que el criterio es el mismo que el de
la lectura por ticker.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import Form144Notice, InsiderFiling, InsiderTransaction
from app.services import insider_service
from app.services.insider_summary import (
    dedupe_transactions,
    insider_identity_key,
    normalize_insider_text,
)
from app.services.pdmr_monetary_quality import monetary_fields, transaction_money

SIDES = {"buy": "P", "sell": "S"}


def _side(code: str | None, acquired_disposed: str | None) -> str | None:
    if code == "P":
        return "compra"
    if code == "S":
        return "venta"
    return None


def ticker_list(raw: str | None) -> list[str]:
    """Simbolos de un emisor multiclase: "LEN, LEN.B", "LEN;LEN.B", " len ,len.b"."""
    if not raw:
        return []
    return [t.strip().upper() for t in str(raw).replace(";", ",").split(",") if t.strip()]


def primary_ticker(raw: str | None) -> str | None:
    """Simbolo representativo para listar al emisor una sola vez.

    Un Form 4 de un emisor con varias clases trae "LEN, LEN.B" (o "GTX,GTXAP").
    Sin normalizar, el mismo emisor aparece como dos empresas ("LEN" y
    "LEN, LEN.B") y sus compras no suman en cluster. Se usa el primer simbolo
    de la lista solo como representante (no se afirma que sea el principal);
    el dato original se conserva en `issuer_tickers_raw`.
    """
    symbols = ticker_list(raw)
    return symbols[0] if symbols else raw


def _identity_fields(data_quality: Any, fingerprint: Any, filing_hash: Any, amends: Any,
                     tx_date: Any, raw_price: Any, raw_value: Any) -> dict[str, Any]:
    """Identidad privada para deduplicar (nunca sale en la respuesta).

    Es la misma evidencia que usa ``insider_summary.dedupe_transactions``
    para la ficha: saldo tras la operación, titularidad y título. Sin ella
    dos tramos idénticos del mismo día podrían ser operaciones distintas.
    """
    quality = data_quality if isinstance(data_quality, dict) else {}
    return {
        "_tx_date": tx_date,
        "_raw_price": raw_price,
        "_raw_value": raw_value,
        "_holdings_after": quality.get("holdings_after"),
        "_ownership": quality.get("ownership"),
        "_security": quality.get("security_title"),
        "_fingerprint": fingerprint,
        "_filing_hash": filing_hash,
        "_amends": amends,
    }


def _tx_dict(row: InsiderTransaction, filing: InsiderFiling, line: int) -> dict[str, Any]:
    return {
        **_identity_fields(
            row.data_quality, row.fingerprint, filing.raw_sha256,
            filing.amends_accession, row.tx_date, row.price, row.value,
        ),
        "ticker": primary_ticker(row.issuer_ticker or filing.issuer_ticker),
        "issuer_tickers_raw": row.issuer_ticker or filing.issuer_ticker,
        "issuer_name": filing.issuer_name,
        "insider": row.insider,
        "insider_cik": row.insider_cik,
        "role": row.role,
        "officer_title": row.officer_title,
        "multi_reporter": bool(row.multi_reporter),
        "type": row.code,
        "acquired_disposed": row.acquired_disposed,
        "shares": row.shares,
        **transaction_money(row, row.form or filing.form),
        # Divisa declarada por transaccion. SEC Form 4: siempre USD (se
        # declara y liquida en USD). PDMR UK: la que traiga la fuente; si
        # falta (93/307 en el feed real), None -> UI: "divisa no informada".
        "currency": ((row.data_quality or {}).get("currency")
        if isinstance(row.data_quality, dict) else None)
        or ("USD" if row.form in ("4", "4/A", "5", "5/A") else None),
        "date": row.tx_date or filing.filing_date,
        "is_derivative": bool(row.is_derivative),
        "rule_10b5_1": bool(row.rule_10b5_1),
        "accession_number": row.accession_number,
        "tx_line": line,
        "filing_date": filing.filing_date,
        "source_url": row.source_url or filing.source_url,
        "form": row.form or filing.form,
    }


def _tx_dict_from_row(row: Any, line: int) -> dict[str, Any]:
    """``_tx_dict`` sobre la fila de columnas del feed (misma salida exacta).

    Los labels del SELECT se leen por nombre; cualquier deriva de campos entre
    este builder y ``_tx_dict`` la cubren los tests de contrato del feed.
    """
    data_quality = row["data_quality"]
    tx_form = row["tx_form"]
    return {
        **_identity_fields(
            data_quality, row["fingerprint"], row["filing_hash"],
            row["amends_accession"], row["tx_date"], row["price"], row["value"],
        ),
        "ticker": primary_ticker(row["tx_issuer_ticker"] or row["filing_issuer_ticker"]),
        "issuer_tickers_raw": row["tx_issuer_ticker"] or row["filing_issuer_ticker"],
        "issuer_name": row["issuer_name"],
        "insider": row["insider"],
        "insider_cik": row["insider_cik"],
        "role": row["role"],
        "officer_title": row["officer_title"],
        "multi_reporter": bool(row["multi_reporter"]),
        "type": row["code"],
        "acquired_disposed": row["acquired_disposed"],
        "shares": row["shares"],
        **monetary_fields(
            tx_form or row["filing_form"], row["accession_number"], row["price"], row["value"],
            shares=row["shares"], is_derivative=bool(row["is_derivative"]),
            security_title=(data_quality or {}).get("security_title") if isinstance(data_quality, dict) else None,
        ),
        # Divisa declarada por transaccion. SEC Form 4: siempre USD (se
        # declara y liquida en USD). PDMR UK: la que traiga la fuente; si
        # falta (93/307 en el feed real), None -> UI: "divisa no informada".
        "currency": ((data_quality or {}).get("currency")
        if isinstance(data_quality, dict) else None)
        or ("USD" if tx_form in ("4", "4/A", "5", "5/A") else None),
        "date": row["tx_date"] or row["filing_date"],
        "is_derivative": bool(row["is_derivative"]),
        "rule_10b5_1": bool(row["rule_10b5_1"]),
        "accession_number": row["accession_number"],
        "tx_line": line,
        "filing_date": row["filing_date"],
        "source_url": row["tx_source_url"] or row["filing_source_url"],
        "form": tx_form or row["filing_form"],
    }


def _exact_copy_key(tx: dict) -> tuple | None:
    """Copia exacta dentro de la MISMA presentación, o None si no hay prueba.

    REPX salía dos veces idéntico en la tabla «Todas»: misma operación
    reingestada en el mismo accession (a veces con la divisa declarada en
    una copia y no en la otra, por eso la divisa no forma parte de la
    clave). La prueba es el saldo tras la operación: dos tramos reales
    idénticos dejan saldos distintos; una copia repite el mismo saldo.
    Sin saldo no se presume duplicado (multiplicidad legítima).
    """
    holdings = tx.get("_holdings_after")
    if holdings is None or not tx.get("accession_number"):
        return None
    insider = insider_identity_key(tx.get("insider"), tx.get("insider_cik"))
    tx_date = tx.get("_tx_date") or tx.get("tx_date")
    shares, price = tx.get("shares"), tx.get("_raw_price", tx.get("price"))
    if insider == "?" or not tx_date or shares is None or price is None:
        return None
    return (
        tx["accession_number"], str(tx.get("ticker") or "").upper(), insider,
        str(tx.get("type") or tx.get("code") or "").upper(), str(tx_date),
        float(shares), float(price), float(tx.get("_raw_value") or 0) if tx.get("_raw_value") is not None else None,
        bool(tx.get("is_derivative")),
        str(tx.get("acquired_disposed") or "").upper(),
        float(holdings), tx.get("_ownership"),
        str(tx.get("_security") or "").strip().casefold(),
    )


def dedupe_insider_txs(txs: list[dict]) -> tuple[list[dict], int]:
    """Una operación, una fila: copias exactas y repeticiones entre filings.

    Misma regla que la ficha (``insider_summary.dedupe_transactions``):
    enmienda/original y reingestas con saldo+titularidad+título que
    corroboran cuentan una vez; tramos distintos se conservan. Lo usan el
    feed (filas, totales y señales salen de las mismas filas) y el
    agregado por empresa, para que totales y filas cuadren.
    """
    seen: set[tuple] = set()
    unique: list[dict] = []
    for tx in txs:
        key = _exact_copy_key(tx)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        unique.append(tx)
    # Copia exacta re-presentada bajo OTRO accession (enmienda/copia sin
    # saldo que lo corrobore): visible idéntica y contaba dos veces pese al
    # aviso de deduplicación, porque _exact_copy_key exige saldo y la clave
    # de la UI incluía el accession. Emparejamiento uno a uno entre
    # accessions: la multiplicidad DENTRO de un accession (tramos reales
    # idénticos) se conserva; entre accessions se conserva el máximo por
    # accession, no la suma de copias.
    def _visible_key(tx: dict) -> tuple | None:
        insider = insider_identity_key(tx.get("insider"), tx.get("insider_cik"))
        tx_date = tx.get("_tx_date") or tx.get("date")
        if not tx.get("ticker") or insider == "?" or not tx_date or tx.get("shares") is None:
            return None
        return (
            str(tx["ticker"]).upper(), insider,
            # Cargo VISIBLE único, como en la UI (officer_title || role):
            # exigir ambos campos dejaba pasar la copia reingestada que
            # guarda el mismo cargo solo en uno de ellos («CEO» en role
            # sin officer_title, o al revés) y se veía/contaba dos veces.
            normalize_insider_text(tx.get("officer_title") or tx.get("role")),
            str(tx.get("type") or tx.get("code") or "").upper(),
            str(tx.get("acquired_disposed") or "").upper(), str(tx_date),
            float(tx["shares"]),
            float(tx["_raw_price"]) if tx.get("_raw_price") is not None else None,
            float(tx["_raw_value"]) if tx.get("_raw_value") is not None else None,
            # Divisa declarada en una copia y no en otra no distingue la
            # operación; 4 y 4/A tampoco (enmienda). PDMR/CA sí.
            tx.get("form") if tx.get("form") in ("PDMR", "CA-INSIDER") else "SEC",
            bool(tx.get("is_derivative")),
            bool(tx.get("rule_10b5_1")),
        )

    per_accession: dict[tuple, dict[str, int]] = {}
    for tx in unique:
        key = _visible_key(tx)
        if key is not None:
            counts = per_accession.setdefault(key, {})
            accession = str(tx.get("accession_number") or "")
            counts[accession] = counts.get(accession, 0) + 1
    keep_max = {key: max(counts.values()) for key, counts in per_accession.items()}
    kept_counts: dict[tuple, int] = {}
    collapsed: list[dict] = []
    for tx in unique:
        key = _visible_key(tx)
        if key is not None:
            kept_counts[key] = kept_counts.get(key, 0) + 1
            if kept_counts[key] > keep_max[key]:
                continue
        collapsed.append(tx)
    unique = collapsed
    rows = [
        {
            **tx,
            "_key": "{}|{}".format(
                str(tx.get("ticker") or "").upper(),
                insider_identity_key(tx.get("insider"), tx.get("insider_cik")),
            ),
            "tx_date": tx.get("_tx_date") or tx.get("tx_date"),
            "code": tx.get("type") or tx.get("code"),
            "price": tx.get("_raw_price", tx.get("price")),
            "holdings_after": tx.get("_holdings_after"),
            "ownership": tx.get("_ownership"),
        }
        for tx in unique
    ]
    deduped, removed = dedupe_transactions(rows)
    for tx in deduped:
        for private in ("_key", "_tx_date", "_raw_price", "_raw_value", "_holdings_after",
                        "_ownership", "_security", "_fingerprint", "_filing_hash", "_amends",
                        "holdings_after", "ownership"):
            tx.pop(private, None)
    return deduped, len(txs) - len(deduped)


def _group_tranches(items: list[dict]) -> list[dict]:
    """Agrupa los tramos de una misma operacion (mismo filing + insider + codigo + fecha).

    Un Form 4 suele desglosar una venta en decenas de tramos a distintos
    precios (mismo accession, una fila por tramo): mostrados sueltos la tabla
    es ruido puro (cientos de filas para decenas de operaciones). Se agregan:
    acciones sumadas, precio medio ponderado (importe / acciones), importe
    total. ``tranches`` cuenta los tramos que componen la fila.
    """
    groups: dict[tuple, dict] = {}
    order: list[tuple] = []
    for tx in items:
        key = (tx.get("accession_number"), tx.get("insider"), tx.get("type"), tx.get("form"), tx.get("currency"), tx.get("date"))
        group = groups.get(key)
        if group is None:
            group = dict(tx)
            group["tranches"] = 0
            group["_shares_sum"] = 0.0
            group["_value_sum"] = 0.0
            group["_value_complete"] = True
            group["_shares_complete"] = True
            groups[key] = group
            order.append(key)
        group["tranches"] += 1
        # Planificado solo si TODOS los tramos de la operacion lo son.
        group["rule_10b5_1"] = bool(group.get("rule_10b5_1")) and bool(tx.get("rule_10b5_1"))
        if tx.get("shares") is not None:
            group["_shares_sum"] += float(tx["shares"])
        else:
            group["_shares_complete"] = False
        if tx.get("value") is not None:
            group["_value_sum"] += float(tx["value"])
        else:
            group["_value_complete"] = False
    grouped: list[dict] = []
    for key in order:
        group = groups[key]
        shares = group.pop("_shares_sum")
        value = group.pop("_value_sum")
        if shares:
            group["shares"] = shares
            if value:
                group["price"] = value / shares
        if value:
            group["value"] = value
        value_complete = group.pop("_value_complete")
        shares_complete = group.pop("_shares_complete")
        if not value_complete:
            group["value"] = None
        if not shares_complete:
            group["shares"] = None
        if not value_complete or not shares_complete:
            group["price"] = None
        grouped.append(group)
    grouped.sort(key=lambda t: (str(t.get("date") or ""), str(t.get("accession_number") or "")), reverse=True)
    return grouped


def build_feed(
    db: Session,
    *,
    days: int = 90,
    side: str = "all",
    ticker: str | None = None,
    limit: int = 100,
    today: date | None = None,
) -> dict[str, Any]:
    """Operaciones P/S no derivadas de los ultimos ``days`` dias + senales."""
    today = today or date.today()
    cutoff = (today - timedelta(days=days)).isoformat()
    wanted = ticker.strip().upper() if ticker else None

    # Columnas, no entidades ORM: la respuesta muestra ``limit`` filas pero la
    # ventana entera se usa para totales y senales; instanciar un ORM por fila
    # era el 64% del coste (benchmark sintetico 45k filas, 2026-10-31: 1.013 ms
    # ORM vs 346 ms solo columnas). Mismos valores, mismo WHERE.
    tx_t = InsiderTransaction
    stmt = (
        select(
            tx_t.issuer_ticker.label("tx_issuer_ticker"),
            InsiderFiling.issuer_ticker.label("filing_issuer_ticker"),
            InsiderFiling.issuer_name.label("issuer_name"),
            tx_t.insider.label("insider"),
            tx_t.insider_cik.label("insider_cik"),
            tx_t.role.label("role"),
            tx_t.officer_title.label("officer_title"),
            tx_t.multi_reporter.label("multi_reporter"),
            tx_t.code.label("code"),
            tx_t.acquired_disposed.label("acquired_disposed"),
            tx_t.shares.label("shares"),
            tx_t.price.label("price"),
            tx_t.data_quality.label("data_quality"),
            tx_t.value.label("value"),
            tx_t.tx_date.label("tx_date"),
            InsiderFiling.filing_date.label("filing_date"),
            tx_t.is_derivative.label("is_derivative"),
            tx_t.rule_10b5_1.label("rule_10b5_1"),
            tx_t.accession_number.label("accession_number"),
            tx_t.source_url.label("tx_source_url"),
            InsiderFiling.source_url.label("filing_source_url"),
            tx_t.form.label("tx_form"),
            InsiderFiling.form.label("filing_form"),
            tx_t.fingerprint.label("fingerprint"),
            InsiderFiling.raw_sha256.label("filing_hash"),
            InsiderFiling.amends_accession.label("amends_accession"),
        )
        .join(InsiderFiling, tx_t.filing_id == InsiderFiling.id)
        .where(
            tx_t.is_derivative.is_(False),
            tx_t.code.in_(("P", "S")),
            func.coalesce(tx_t.tx_date, InsiderFiling.filing_date) >= cutoff,
            *tenant_filters(db, InsiderTransaction, InsiderFiling),
        )
    )
    rows = db.execute(stmt).mappings().all()
    if wanted:
        # Mismo criterio que la lista mostrada: separadores, espacios y mayusculas.
        rows = [
            row
            for row in rows
            if wanted in ticker_list(row["tx_issuer_ticker"] or row["filing_issuer_ticker"])
        ]

    def is_future(row: Any) -> bool:
        # A past transaction is not observable until its filing is published.
        return ((row["tx_date"] or row["filing_date"] or "") > today.isoformat()
                or (row["filing_date"] or "") > today.isoformat())

    future_rows = [row for row in rows if is_future(row)]
    rows = [row for row in rows if not is_future(row)]
    txs = [_tx_dict_from_row(row, i) for i, row in enumerate(rows)]
    # Deduplicar ANTES de totales, señales y filas: la misma operación
    # reingestada (REPX duplicado en «Todas») contaba dos veces en los
    # totales aunque la tabla la pintara una. Una sola lista deduplicada
    # alimenta las tres lecturas y cuadran entre sí.
    txs, duplicates_removed = dedupe_insider_txs(txs)
    txs.sort(key=lambda t: (str(t["date"] or ""), str(t["accession_number"])), reverse=True)

    # Totales y senales: solo Form 4/4A (SEC, importe declarado en USD).
    # Canada (currency=None) y PDMR (GBP/EUR/USD/sin divisa) se listan con su
    # divisa declarada pero jamas se suman a cabeceras en USD ni alimentan
    # senales pensadas para Form 4 (umbrales en USD, 10b5-1, clusters SEC).
    form4 = [t for t in txs if t["form"] in ("4", "4/A", "5", "5/A") and t["currency"] == "USD"]
    signals = insider_service.detect_signals(form4)
    clusters = [s for s in signals if s["signal"] == "cluster_buy"]
    c_suite = [s for s in signals if s["signal"] == "c_suite_buy"]
    big_buys = [s for s in signals if s["signal"] == "big_buy"]
    # La misma compra no cuenta dos veces por calificar en dos secciones:
    # si ya es «gran compra», sale de CEO/CFO en el origen (la UI ya lo
    # tapaba, pero los conteos de la API seguían duplicándola).
    def _signal_identity(signal: dict) -> tuple:
        return (
            str(signal.get("ticker") or "").upper(),
            str(signal.get("insider") or "").strip().casefold(),
            str(signal.get("date") or "")[:10],
            signal.get("value"),
            str(signal.get("accession_number") or ""),
        )

    big_identities = {_signal_identity(s) for s in big_buys}
    c_suite = [s for s in c_suite if _signal_identity(s) not in big_identities]
    c_suite.sort(key=lambda s: str(s.get("date") or ""), reverse=True)
    clusters.sort(key=lambda s: str(s.get("window_start") or ""), reverse=True)
    big_buys.sort(key=lambda s: float(s.get("value") or 0), reverse=True)

    code = SIDES.get(side)
    shown = _group_tranches([t for t in txs if code is None or t["type"] == code])

    buys = [t for t in form4 if t["type"] == "P"]
    sells = [t for t in form4 if t["type"] == "S"]

    def _amounts(items: list[dict], prefix: str) -> dict[str, float | int | None]:
        known = sum(float(t["value"]) for t in items if t.get("value") is not None)
        missing = sum(t.get("value") is None for t in items)
        # Un subtotal no se publica como total. Se conserva para auditoria,
        # y la UI ya representa los importes desconocidos con un guion.
        return {
            f"{prefix}_value": None if missing else known,
            f"{prefix}_known_value": known,
            f"{prefix}_value_missing": missing,
        }

    total_filings = (
        db.scalar(
            select(func.count())
            .select_from(InsiderFiling)
            .where(*tenant_filters(db, InsiderFiling))
        )
        or 0
    )
    # Avisos Form 144 persistidos (venta PROPUESTA, Rule 144): se listan
    # aparte y JAMAS entran en buys/sells/totales de operaciones: un aviso
    # no es una venta ejecutada. Solo lectura local, sin red.
    notice_stmt = (
        select(
            Form144Notice.issuer_ticker.label("issuer_ticker"),
            Form144Notice.issuer_name.label("issuer_name"),
            Form144Notice.seller_name.label("seller_name"),
            Form144Notice.relationships.label("relationships"),
            Form144Notice.shares_to_sell.label("shares_to_sell"),
            Form144Notice.aggregate_market_value.label("aggregate_market_value"),
            Form144Notice.shares_outstanding.label("shares_outstanding"),
            Form144Notice.approx_sale_date.label("approx_sale_date"),
            Form144Notice.exchange.label("exchange"),
            Form144Notice.broker_name.label("broker_name"),
            Form144Notice.plan_adoption_dates.label("plan_adoption_dates"),
            Form144Notice.is_amendment.label("is_amendment"),
            Form144Notice.form.label("form"),
            Form144Notice.filing_date.label("filing_date"),
            Form144Notice.accession_number.label("accession_number"),
            Form144Notice.source_url.label("source_url"),
            Form144Notice.status.label("status"),
        )
        .where(
            Form144Notice.filing_date >= cutoff,
            *tenant_filters(db, Form144Notice),
        )
        .order_by(Form144Notice.filing_date.desc())
    )
    notice_rows = db.execute(notice_stmt).mappings().all()
    if wanted:
        notice_rows = [row for row in notice_rows if wanted in ticker_list(row["issuer_ticker"])]
    proposed_sales = [
        {
            "ticker": primary_ticker(row["issuer_ticker"]),
            "issuer_tickers_raw": row["issuer_ticker"],
            "issuer_name": row["issuer_name"],
            "seller": row["seller_name"],
            "relationships": row["relationships"] or [],
            "shares": row["shares_to_sell"],
            "market_value": row["aggregate_market_value"],
            # Porcentaje de las acciones en circulacion: DERIVADO de cifras
            # declaradas en el aviso; None si falta cualquiera de las dos.
            "pct_of_shares_outstanding": (
                round(100.0 * float(row["shares_to_sell"]) / float(row["shares_outstanding"]), 4)
                if row["shares_to_sell"] is not None and row["shares_outstanding"]
                else None
            ),
            "approx_sale_date": row["approx_sale_date"],
            "filing_date": row["filing_date"],
            "exchange": row["exchange"],
            "broker": row["broker_name"],
            "plan_adoption_dates": row["plan_adoption_dates"] or [],
            "has_10b5_1_plan": bool(row["plan_adoption_dates"]),
            "is_amendment": bool(row["is_amendment"]),
            "form": row["form"],
            "status": row["status"],
            "accession_number": row["accession_number"],
            "source_url": row["source_url"],
        }
        for row in notice_rows
    ]
    with_data = (
        db.scalar(
            select(func.count(func.distinct(InsiderTransaction.filing_id))).where(
                *tenant_filters(db, InsiderTransaction)
            )
        )
        or 0
    )
    # Frescura sobre TODAS las filas deduplicadas de la ventana, antes del
    # filtro por lado, del agrupado en tramos y del límite de filas: derivarla
    # en la UI de las secciones visibles (capadas a 10/20/100) declaraba una
    # fecha más antigua que la real. Operación y filing son fechas distintas:
    # la primera dice cuándo se operó, la segunda cuándo se supo.
    def _latest(field: str) -> str | None:
        dates = [str(t[field])[:10] for t in txs if t.get(field)]
        return max(dates) if dates else None

    return {
        "status": "ok",
        "as_of": today.isoformat(),
        "latest_transaction_date": _latest("date"),
        "latest_filing_date": _latest("filing_date"),
        "days": days,
        "side": side,
        "ticker": wanted,
        "excluded_future_rows": len(future_rows),
        "totals": {
            "buy_count": len(buys),
            **_amounts(buys, "buy"),
            "sell_count": len(sells),
            **_amounts(sells, "sell"),
            "filings_total": total_filings,
            "filings_with_transactions": with_data,
            "filings_pending": max(0, total_filings - with_data),
            "proposed_sales_count": len(proposed_sales),
            # Copias de la misma operación retiradas antes de sumar: se
            # declara, no se oculta (totales = filas deduplicadas).
            "duplicates_removed": duplicates_removed,
            # Conteos de señales ANTES de capar las listas (10/20/10): la
            # cabecera no puede decir «10 clusters» si hay 14.
            "clusters_count": len(clusters),
            "c_suite_buys_count": len(c_suite),
            "big_buys_count": len(big_buys),
        },
        "proposed_sales": proposed_sales[:50],
        "clusters": clusters[:10],
        "c_suite_buys": c_suite[:20],
        "big_buys": big_buys[:10],
        "count": len(shown),
        "transactions": [
            {
                "ticker": t["ticker"],
                "issuer_tickers_raw": t["issuer_tickers_raw"],
                "issuer_name": t["issuer_name"],
                "insider": t["insider"],
                "role": t["role"],
                "officer_title": t["officer_title"],
                "side": _side(t["type"], t["acquired_disposed"]),
                "code": t["type"],
                "shares": t["shares"],
                "price": t["price"],
                "value": t["value"],
                "date": t["date"],
                "multi_reporter": t["multi_reporter"],
                "tranches": t["tranches"],
                "rule_10b5_1": t["rule_10b5_1"],
                "accession_number": t["accession_number"],
                "source_url": t["source_url"],
                "form": t["form"],
                "currency": t["currency"],
                **({"monetary_verification": t["monetary_verification"]} if "monetary_verification" in t else {}),
            }
            for t in shown[:limit]
        ],
    }
