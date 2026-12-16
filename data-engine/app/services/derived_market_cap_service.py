"""Market cap derivado cuando ningun proveedor lo cubre (QA: AENA/ASML N/D).

market_cap = ultimo precio (MarketPrice, cierre fechado, <= 7 dias) x
acciones en circulacion. Las acciones salen del shares_outstanding reportado
(SEC dei tras la cobertura de capital); para emisores ESEF sin conteo XBRL
(AENA: su filing 2024 no etiqueta acciones, medido) se derivan como
net_income / eps_diluted DEL MISMO ejercicio - media ponderada reportada,
no un conteo actual, y asi se declara.

El derivado es RESPALDO: un market_cap de proveedor (FMP_profile) nunca se
pisa. El hecho se escribe is_reported=False, source_type="derived", con la
fecha del precio como period y la divisa de la compania como unit (o la
moneda de cotizacion declarada si aquella no consta). Sin
precio fresco o sin acciones: no se escribe nada (N/D honesto, nunca
inventado). Idempotente: cada refresco reemplaza los derivados anteriores.

Escritura acotada (revision auditor 19-oct-2026): se calcula SIEMPRE el
valor actual y solo se escribe cuando difiere de lo almacenado (valor,
divisa, periodo o ajuste) o cuando una fila identica supera DERIVED_TTL
(6h). Una fila erronea se corrige en la primera lectura aunque sea
fresca: el TTL acota reescrituras, nunca blinda un valor malo. Si el
respaldo pierde su base (sin precio fresco, sin acciones o con cap de
proveedor fresco) el derivado se BORRA: un valor viejo servido como
vigente es peor que un N/D. Al refrescar se ACTUALIZA la fila existente
en vez de delete+insert y se borran los duplicados: dos GET a la vez
convergen en la misma fila y no nacen filas gemelas (la carrera residual
del primer derivado simultaneo la repara el siguiente refresco). El
barrido nocturno llama con ttl=None: sin reescrituras de filas
identicas; escribe solo cuando algo cambia.

Los recuentos de acciones son de la fecha de SU hecho y el precio es de
hoy: si hubo un split entre ambos, el cap sale desplazado por el factor
(caso real medido en prod 19-oct-2026: AENA, split 10:1 tras el FY2025 -
precio post-split 25,70 x acciones pre-split 153M = 3,93B en vez de
~39,3B; el PER ya lo corregia, el cap no). Misma regla que el PER y que
long_term_model_service: se multiplica por el factor acumulado de los
splits posteriores al cierre del periodo del hecho; sin CorporateAction
registrado, factor 1 (nunca se adivina). El ajuste se declara:
is_adjusted=True y la base lo nombra. Si el ultimo cierre es anterior a un
split ya efectivo, la base del precio es desconocida: N/D (como la
valoracion, #3227), nunca un cap que puede salir x factor.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import FinancialFact, MarketPrice
from app.models.entities import Company
from app.services.price_units import close_in_company_currency
from app.services.split_adjustment import (
    fact_split_factor,
    split_after_price,
    split_events_by_company,
)
from app.valuation.currency import is_currency_code, normalize_currency
from app.valuation.engines.base import ADR_TAG_PREFIX, adr_ratio

MAX_PRICE_AGE = timedelta(days=7)
DERIVED_SOURCE = "derived"
# Frescura de un derivado para NO reescribirlo: un backup calculado no
# cambia mas rapido que sus entradas (cierre diario + hechos anuales).
DERIVED_TTL = timedelta(hours=6)


def _derived_rows(db: Session, company: Company, tenant_filter) -> list[FinancialFact]:
    return list(db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
            FinancialFact.source_type == DERIVED_SOURCE,
            tenant_filter,
        )
        .order_by(FinancialFact.updated_at.desc(), FinancialFact.id.desc())
    ).all())


def _age(updated_at: datetime, now: datetime) -> timedelta:
    # SQLite devuelve datetimes naive aunque la columna sea tz-aware.
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    return now - updated_at


def _latest_price(db: Session, company: Company, *, today: date) -> MarketPrice | None:
    return db.scalars(
        select(MarketPrice)
        .where(
            MarketPrice.company_id == company.id,
            MarketPrice.close > 0,
            MarketPrice.date.between(today - MAX_PRICE_AGE, today),
        )
        .order_by(MarketPrice.date.desc())
        .limit(1)
    ).first()


def _available_on(day: date):
    """No adelantar un dato ni su publicación (también periodos ISO con :FY).

    Un dato heredado sin fecha de filing conserva la regla por periodo.
    La condición se aplica antes del LIMIT para no ocultar la fila anterior.
    """
    return (
        or_(FinancialFact.filed.is_(None), FinancialFact.filed <= day),
        or_(~FinancialFact.period.like("____-__-__%"),
            func.substr(FinancialFact.period, 1, 10) <= day.isoformat()),
    )


def _available_cap_row(row: FinancialFact, day: date) -> bool:
    """Mismo corte para los lectores que reciben el lote ya cargado."""
    filed = getattr(row, "filed", None)
    if filed is not None and filed > day:
        return False
    period = str(row.period or "")[:10]
    return not (len(period) == 10 and period[4] == period[7] == "-" and period > day.isoformat())


def _latest_fact(
    db: Session, company: Company, metric: str, *, today: date | None = None,
) -> FinancialFact | None:
    today = today or datetime.now(UTC).date()
    row = db.scalars(
        select(FinancialFact).options(selectinload(FinancialFact.source))
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == metric,
            FinancialFact.is_reported.is_(True),
            *_available_on(today),
        )
        .order_by(FinancialFact.period.desc(), FinancialFact.id.desc())
        .limit(1)
    ).first()

    from app.services.esef_fact_quarantine import fact_quarantine_reason

    return row if row is None or not fact_quarantine_reason(row) else None


def _vendor_market_cap_fresh(db: Session, company: Company, price_date: date, *, today: date) -> bool:
    """Hay market_cap de proveedor igual o mas reciente que nuestro precio."""
    vendor = db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
            FinancialFact.is_reported.is_(True),
            FinancialFact.source_type != DERIVED_SOURCE,
            *_available_on(today),
        )
        .order_by(FinancialFact.period.desc(), FinancialFact.id.desc())
        .limit(1)
    ).first()
    if vendor is None:
        return False
    try:
        return date.fromisoformat(str(vendor.period).split(":")[0]) >= price_date
    except ValueError:
        return False


def _split_note(factor: Decimal) -> str:
    return "" if factor == 1 else f", acciones ajustadas por split x{factor.normalize():f}"


def _flow_period(row: FinancialFact) -> tuple[str, str] | None:
    end, _, label = (row.period or "").strip().upper().partition(":")
    quarter = (row.fiscal_quarter or "").strip().upper()
    label = "FY" if label == "ANNUAL" else label
    quarter = "FY" if quarter == "ANNUAL" else quarter
    if not end or (quarter and label and quarter != label):
        return None
    return end, quarter or label or "FY"


def _implied_shares(income: FinancialFact, eps: FinancialFact) -> Decimal | None:
    """Beneficio y BPA deben corresponder al mismo periodo y moneda."""
    from app.valuation.currency import monetary_amount_scale

    if eps.fiscal_year is None or eps.fiscal_year != income.fiscal_year:
        return None
    period = _flow_period(eps)
    if period is None or period != _flow_period(income):
        return None
    # Hay BPA históricos con la moneda sola, además de EUR/share(s).
    # No aceptar como importe por acción un ratio o un importe por bono.
    raw, separator, denominator = (eps.unit or "").partition("/")
    if separator and denominator.strip().lower() not in {"share", "shares"}:
        return None
    per_share = monetary_amount_scale(raw)
    total = monetary_amount_scale(income.unit)
    if not per_share or not total or per_share[0] != total[0]:
        return None
    if eps.value is None or income.value is None:
        return None
    amount, per = Decimal(income.value), Decimal(eps.value)
    if not amount.is_finite() or not per.is_finite() or amount <= 0 or per <= 0:
        return None
    # GBP / (GBp por acción), por ejemplo, requiere dividir cada magnitud
    # por su escala. No hay conversión FX ni se redondean importes antes.
    return (amount * per_share[1]) / (per * total[1])


def _shares_outstanding(
    db: Session,
    company: Company,
    *,
    events: list[tuple[date, Decimal]] | None = None,
    cutoff: date | None = None,
    today: date | None = None,
) -> tuple[Decimal, str, Decimal] | None:
    """(acciones actuales, base, factor split): reported SEC dei o derivado
    net_income/eps ESEF. El recuento se expresa en acciones ACTUALES: se
    multiplica por el factor acumulado de los splits posteriores al cierre
    del periodo del hecho (misma regla que long_term_model_service y que
    el ajuste de EPS del PER). Un 10-K publicado tras el split ya viene
    reexpresado: regla unica fact_split_factor (consciente del `filed`).
    ``cutoff`` = fecha del cierre: un split posterior al precio no entra.
    ``today`` = fecha de información disponible, no la fecha del split."""
    today = today or datetime.now(UTC).date()
    if events is None:
        events = split_events_by_company(db, [company.id]).get(company.id, [])
    shares = _latest_fact(db, company, "shares_outstanding", today=today)
    if shares is not None and shares.value and Decimal(shares.value) > 0:
        factor = fact_split_factor(
            events, period=shares.period, filed=shares.filed, cutoff=cutoff
        )
        return Decimal(shares.value) * factor, (
            "reported_shares_outstanding" + _split_note(factor)
        ), factor
    eps = _latest_fact(db, company, "eps_diluted", today=today)
    income = _latest_fact(db, company, "net_income", today=today)
    if (
        eps is not None
        and income is not None
        and (count := _implied_shares(income, eps)) is not None
    ):
        # El periodo del EPS ancla el factor (mismo ejercicio que el
        # net_income por la guarda de arriba).
        factor = fact_split_factor(
            events, period=eps.period, filed=eps.filed, cutoff=cutoff
        )
        return count * factor, (
            f"derived_net_income_over_eps FY{eps.fiscal_year}" + _split_note(factor)
        ), factor
    return None


def refresh_derived_market_cap(
    db: Session,
    company: Company,
    *,
    today: date | None = None,
    ttl: timedelta | None = DERIVED_TTL,
) -> dict[str, Any]:
    """Escribe (o refresca) el market_cap derivado de una empresa."""
    today = today or datetime.now(UTC).date()
    now = datetime.now(UTC)
    tenant_id = db.info.get("tenant_id")
    tenant_filter = (
        FinancialFact.tenant_id == tenant_id
        if tenant_id is not None
        else FinancialFact.tenant_id.is_(None)
    )
    existing = _derived_rows(db, company, tenant_filter)
    newest = existing[0] if existing else None

    def _drop_derived() -> None:
        # Sin base el respaldo se BORRA, no se conserva: servir un valor
        # viejo como vigente es peor que un N/D (revision auditor).
        for row in existing:
            db.delete(row)
        db.flush()

    price = _latest_price(db, company, today=today)
    if price is None:
        _drop_derived()
        return {"status": "unavailable", "reason": "no_fresh_price"}
    if _vendor_market_cap_fresh(db, company, price.date, today=today):
        _drop_derived()
        return {"status": "skipped", "reason": "vendor_market_cap_fresh"}
    events = split_events_by_company(db, [company.id]).get(company.id, [])
    # Cierre anterior a un split ya efectivo: su base es desconocida (vieja si
    # no hubo refresco, ya ajustada si un refresco reescribio la serie), asi
    # que precio x acciones no se calcula: N/D, como el margen de seguridad y
    # el DCF inverso de la valoracion (misma regla split_after_price, #3227).
    if split_after_price(events, price.date, today):
        _drop_derived()
        return {"status": "unavailable", "reason": "price_basis_unknown_after_split"}
    shares = _shares_outstanding(db, company, events=events, cutoff=price.date, today=today)
    if shares is None:
        _drop_derived()
        return {"status": "unavailable", "reason": "no_shares"}
    value, basis, split_factor = shares
    # El cap va en la divisa de la compania; un cierre cotizado en otra
    # divisa (SHEL.L en GBp con cuentas en USD) se convierte con FX
    # point-in-time. Sin tipo valido: N/D, nunca peniques etiquetados USD.
    unit = (company.currency or "").strip()
    if is_currency_code(unit):
        close = close_in_company_currency(
            db, Decimal(price.close), quote_currency=price.quote_currency,
            company=company, on=price.date,
        )
        if close is None:
            _drop_derived()
            return {"status": "unavailable", "reason": "no_fx_for_quote_currency"}
    else:
        # Sin divisa de reporte solo consta la unidad explícita del cierre.
        # Convertir peniques a libras no requiere FX. Nunca inferir USD.
        major, divisor = normalize_currency(price.quote_currency)
        if not major or not is_currency_code(price.quote_currency):
            _drop_derived()
            return {"status": "unavailable", "reason": "unknown_cap_currency"}
        unit = major
        close = Decimal(price.close) / divisor
    # Un ADR cotiza por ADR (N ordinarias) y las acciones del filing son
    # ORDINARIAS: precio x acciones salia N veces inflado (BABA 8:1, un cap
    # de billones). Precio por ordinaria = cierre del ADR / N. Ficha marcada
    # ADR sin ratio valido: N/D, nunca un cap con la base equivocada.
    ratio = adr_ratio(company)
    if ratio is None and any(
        str(tag).strip().lower() == "adr" or str(tag).strip().lower().startswith(ADR_TAG_PREFIX)
        for tag in (company.factor_tags or [])
    ):
        _drop_derived()
        return {"status": "unavailable", "reason": "adr_ratio_unknown"}
    if ratio:
        close = close / Decimal(str(ratio))
    # La columna es Numeric(24,6): sin cuantizar a 6 decimales lo calculado
    # (una division larga) nunca iguala lo almacenado y cada GET reescribe
    # (medido con AENA: dos refrescos seguidos devolvian ok, no skipped).
    market_cap = (close * value).quantize(Decimal("0.000001"))
    period = price.date.isoformat()
    adjusted = split_factor != 1
    if newest is not None:
        same = (
            # Postgres Numeric(24,6) devuelve Decimal exacto; SQLite devuelve
            # float y a magnitudes grandes su redondeo supera el quantum
            # (medido: 39,3B -> 1,1e-6). 1e-4 es ordenes de magnitud menor
            # que cualquier cambio real (un tick x acciones >= miles).
            abs(Decimal(newest.value) - market_cap) <= Decimal("0.0001")
            and newest.unit == unit
            and newest.period == period
            and bool(newest.is_adjusted) == adjusted
        )
        # Solo se escribe si el valor cambio (una fila erronea se corrige
        # en la primera lectura) o si una fila identica supera el TTL.
        if same and (ttl is None or _age(newest.updated_at, now) < ttl):
            return {"status": "skipped", "reason": "fresh_derived"}
        # Update-in-place: sin delete+insert no hay ventana sin fila ni
        # duplicados por GET concurrentes.
        newest.value = market_cap
        newest.unit = unit
        newest.period = period
        newest.is_adjusted = adjusted
        newest.confidence = Decimal("0.70")
    else:
        db.add(
            FinancialFact(
                company_id=company.id,
                metric="market_cap",
                value=market_cap,
                unit=unit,
                period=period,
                fiscal_year=None,
                fiscal_quarter=None,
                source_id=None,
                source_type=DERIVED_SOURCE,
                is_reported=False,
                is_adjusted=adjusted,
                confidence=Decimal("0.70"),
            )
        )
    # Reparacion de duplicados (p. ej. dos primeros refrescos concurrentes):
    # se conserva la fila mas reciente y el resto se borra.
    for extra in existing[1:]:
        db.delete(extra)
    db.flush()
    return {
        "status": "ok",
        "market_cap": float(market_cap),
        "price_date": price.date.isoformat(),
        "price": float(close),
        "quote_currency": price.quote_currency,
        "shares_basis": basis,
        "split_factor": float(split_factor),
        "adr_ratio": ratio,
        "currency": unit,
    }


def select_canonical_cap_fact(
    rows: list[FinancialFact], *, today: date | None = None
) -> FinancialFact | None:
    """Selección canónica de la cap en SOLO LECTURA (A20, datos-coherencia).

    Misma regla que ``canonical_market_cap`` sin refrescar ni commitear:
    reportado primero por periodo; un reportado de más de 30 días cede ante
    un derivado de periodo más reciente (sin derivado más reciente se sirve
    el reportado fechado). La usan las lecturas que no pueden escribir: el
    Cerebro (chat y veredicto fundamental, que ordenaban por
    ``fiscal_year/created_at`` y enseñaban otra capitalización que la
    ficha/watchlist/screener para la misma empresa) y el screener real en
    lote (que duplicaba la regla a mano).
    """
    today = today or datetime.now(UTC).date()
    usable = [
        row for row in rows
        if row.value is not None and float(row.value) > 0 and _available_cap_row(row, today)
    ]
    if not usable:
        return None
    usable.sort(key=lambda f: (bool(f.is_reported), str(f.period or "")), reverse=True)
    chosen = usable[0]
    if chosen.is_reported:
        try:
            period_date = date.fromisoformat(str(chosen.period)[:10])
        except ValueError:
            period_date = None
        if period_date is not None and today - period_date > timedelta(days=30):
            derived = [f for f in usable if f.source_type == DERIVED_SOURCE]
            if derived and str(derived[0].period or "") > str(chosen.period or ""):
                # ``usable`` ya va ordenado reportado-primero: el derivado de
                # periodo más reciente es el primero de su grupo tras ordenar
                # solo por periodo.
                chosen = max(derived, key=lambda f: str(f.period or ""))
    return chosen


def canonical_cap_fact_readonly(
    db: Session, company: Company, *, tenant_id: int | None = None
) -> FinancialFact | None:
    """El hecho ``market_cap`` canónico sin refrescar el derivado (chat)."""
    stmt = select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap",
    )
    if tenant_id is not None:
        stmt = stmt.where(FinancialFact.tenant_id == tenant_id)
    return select_canonical_cap_fact(list(db.scalars(stmt).all()))


def canonical_market_cap(db: Session, company: Company) -> dict[str, Any] | None:
    """LA capitalización canónica única (A18, datos-coherencia).

    Una sola lectura para ficha (key-stats) y listas (watchlist): el hecho
    ``market_cap`` de la base — proveedor reportado si existe, derivado
    precio x acciones refrescado en lectura si no — con su fuente y su
    fecha. Antes cada pantalla leía otro proveedor (ficha Yahoo ≤6 h,
    watchlist Finnhub fresca en línea US, backend solo de respaldo) y la
    misma empresa enseñaba tres capitalizaciones según dónde miraras.

    Devuelve ``{value, source, as_of, derived, currency}`` o ``None`` sin
    base (N/D honesto; el llamador decide su respaldo declarado).
    """
    from sqlalchemy import desc
    from sqlalchemy.exc import SQLAlchemyError

    today = datetime.now(UTC).date()

    def _cap_row() -> FinancialFact | None:
        return db.execute(
            select(FinancialFact)
            .where(FinancialFact.company_id == company.id,
                   FinancialFact.metric == "market_cap", *_available_on(today))
            .order_by(desc(FinancialFact.is_reported), desc(FinancialFact.period))
            .limit(1)
        ).scalar_one_or_none()

    def _period_date(row: FinancialFact | None) -> date | None:
        period = str(getattr(row, "period", "") or "")
        try:
            return date.fromisoformat(period[:10])
        except ValueError:
            return None

    cap_row = _cap_row()
    # Reportada vieja (A19): el orden is_reported primero servía un cap de
    # proveedor de hace meses como vigente (su periodo es la fecha de la
    # cotización del backfill, sin cadencia diaria garantizada) tapando el
    # derivado precio x acciones de esta semana. Con más de 30 días se
    # refresca el derivado y manda el de periodo más reciente; sin derivado
    # calculable se sirve la reportada CON su fecha (mejor fechada que N/D).
    stale_reported = (
        cap_row is not None and cap_row.is_reported
        and (period_date := _period_date(cap_row)) is not None
        and (today - period_date).days > 30
    )
    if cap_row is None or stale_reported or (
        not cap_row.is_reported and cap_row.source_type == DERIVED_SOURCE
    ):
        # Un derivado es un respaldo calculado, no un dato: se REFRESCA en
        # cada lectura (un derivado antiguo erróneo se serviría
        # indefinidamente). Idempotente; nunca pisa un cap de proveedor.
        refresh_derived_market_cap(db, company, today=today)
        # get_db cierra la request con rollback: sin commit el derivado
        # recalculado no se persistiría jamás. Si el commit falla, rollback
        # y se sirve el estado anterior: degradación honesta.
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
        refreshed = _cap_row()
        if stale_reported:
            derived_row = db.execute(
                select(FinancialFact)
                .where(FinancialFact.company_id == company.id,
                       FinancialFact.metric == "market_cap",
                       FinancialFact.source_type == DERIVED_SOURCE, *_available_on(today))
                .order_by(desc(FinancialFact.period))
                .limit(1)
            ).scalar_one_or_none()
            derived_date, reported_date = _period_date(derived_row), _period_date(cap_row)
            if derived_row is not None and derived_date is not None and (
                reported_date is None or derived_date > reported_date
            ):
                cap_row = derived_row
            # Sin derivado más reciente: se conserva la reportada fechada.
        else:
            cap_row = refreshed
    if cap_row is None or cap_row.value is None or float(cap_row.value) <= 0:
        return None
    derived = not cap_row.is_reported
    source = (
        f"{cap_row.source_type}"
        + (" (derivada: precio x acciones)" if derived else "")
        + (" · acciones ajustadas por split" if derived and cap_row.is_adjusted else "")
    )
    period = str(cap_row.period or "")
    as_of = period[:10] if len(period) >= 10 and period[4] == "-" and period[7] == "-" else None
    # Base de acciones declarada (ficha ASTS: capitalización un 25,3 % por
    # encima de precio x acciones en circulación de Yahoo, sin decir por
    # qué). Derivada: las acciones que entraron en el producto, con su
    # base. De proveedor: su base no consta en el hecho y no se inventa;
    # la ficha lo rotula como base del proveedor, nunca como diluida.
    basis = "vendor_reported"
    shares = None
    if derived:
        found = _shares_outstanding(
            db, company,
            cutoff=date.fromisoformat(as_of) if as_of else None, today=today,
        )
        if found is not None:
            shares = float(found[0])
            basis = found[1]
    return {
        "value": float(cap_row.value),
        "source": source,
        "as_of": as_of,
        "derived": derived,
        "currency": cap_row.unit,
        "basis": basis,
        "shares": shares,
    }
