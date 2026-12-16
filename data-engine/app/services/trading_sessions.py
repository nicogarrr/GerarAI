"""Sesiones bursatiles entre dos cierres guardados, sin calendario externo.

No hay calendario de mercado por bolsa en el repo (ni dependencia para ello).
Para saber si entre dos cierres guardados de una empresa falta una sesion se
usa un calendario lunes-viernes y, como prueba de festivo, los cierres de las
demas empresas de la misma bolsa (``market_prices`` es global):

- Ningun dia laborable entre los dos cierres: sesiones consecutivas.
- Algun otro valor de la misma bolsa tiene cierre en un dia laborable
  intermedio: ese dia hubo sesion y a esta empresa le falta.
- Los demas valores de la bolsa tienen cierre en ambas fechas y ninguno en
  medio: festivo de la bolsa (como mucho ``MAX_HOLIDAY_WEEKDAYS`` seguidos; mas
  dias sin ningun cierre es un hueco de datos, no un festivo).
- Sin otros valores de la bolsa con cierre en ambas fechas no hay prueba de
  festivo: cada dia laborable intermedio cuenta como sesion que falta.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice

# Cierres de mercado de mas de 2 dias laborables seguidos son excepcionales
# (Viernes Santo + Lunes de Pascua son 2); mas dias sin cierres es un hueco.
MAX_HOLIDAY_WEEKDAYS = 2

# Mismo calendario (NYSE) para todas las etiquetas de bolsa de EE. UU.
_US_EXCHANGES = frozenset({
    "NASDAQ", "NMS", "NGM", "NCM", "NYSE", "NYQ", "NYSEARCA", "PCX", "ARCA",
    "AMEX", "ASE", "BATS", "US",
})
US_EXCHANGES = _US_EXCHANGES

# Etiquetas largas/codigos de plazas de EE. UU. tal como llegan a
# companies.exchange (Finnhub, Yahoo, IBKR). Lista CERRADA a proposito:
# buscar subcadenas («NASDAQ» in etiqueta) clasificaba como EE. UU. plazas
# que no lo son (NASDAQ STOCKHOLM/HELSINKI/DUBAI, NYSE EURONEXT - ...,
# BATS EUROPE, CBOE EUROPE EQUITIES) y el ticker pelado se pedia a
# FMP/Finnhub/Yahoo, que resuelven el gemelo o el ADR americano: un precio
# de otro instrumento guardado como cierre vigente de este listado.
_US_EXCHANGE_LABELS = _US_EXCHANGES | frozenset({
    "NASDAQGS", "NASDAQGM", "NASDAQCM", "NASDAQ BX", "NASDAQ PSX",
    "NASDAQ PHLX", "NYSE AMERICAN", "NYSE MKT", "NYSE ARCA",
    "NYSE CHICAGO", "NYSE NATIONAL", "AMERICAN STOCK EXCHANGE",
    "NEW YORK STOCK EXCHANGE", "BATS BZX", "BATS BYX", "BATS EDGA",
    "BATS EDGX", "CBOE", "CBOE BZX", "CBOE BYX", "CBOE EDGA", "CBOE EDGX",
    "BZX", "BYX", "EDGA", "EDGX", "IEX", "INVESTORS EXCHANGE", "MEMX",
    "MEMBERS EXCHANGE", "LTSE", "LONG-TERM STOCK EXCHANGE", "CHX", "NSX",
    "PHLX", "BX", "PSX", "OTC", "OTC PINK", "OTC MARKETS", "OTCQB", "OTCQX",
    "MIAX PEARL", "BATS EXCHANGE", "NASDAQ NMS", "NASDAQ GLOBAL",
    "NASDAQ CAPITAL",
})
# Prefijos largos con frontera: «NASDAQ NMS - GLOBAL MARKET»,
# «NYSE MKT LLC», «NEW YORK STOCK EXCHANGE, INC.». Sin frontera,
# «NASDAQ GLOBAL...» tambien casaria un hipotetico «NASDAQ GLOBALX».
_US_EXCHANGE_PREFIXES = (
    "NASDAQ NMS", "NASDAQ GLOBAL", "NASDAQ CAPITAL",
    "NEW YORK STOCK EXCHANGE", "NYSE MKT", "NYSE ARCA", "NYSE AMERICAN",
    "AMERICAN STOCK EXCHANGE", "BATS EXCHANGE", "BATS BZX", "CBOE BZX",
    "OTC MARKETS", "OTC PINK",
)


def is_us_exchange_label(exchange: str | None) -> bool:
    """True solo si la etiqueta nombra una plaza de EE. UU. conocida.

    UNKNOWN/vacia no es EE. UU. aqui: quien la acepte como evidencia
    (bulk import en USD) lo decide el llamador, no esta clasificacion.
    """
    label = " ".join((exchange or "").strip().upper().split())
    if label in _US_EXCHANGE_LABELS:
        return True
    return any(
        label.startswith(prefix)
        and len(label) > len(prefix)
        and label[len(prefix)] in " -.,("
        for prefix in _US_EXCHANGE_PREFIXES
    )


def _exchange_group(exchange: str | None) -> frozenset[str]:
    key = (exchange or "").strip().upper()
    if not key:
        return frozenset()
    return _US_EXCHANGES if key in _US_EXCHANGES else frozenset({key})


def weekdays_between(previous: date, latest: date) -> list[date]:
    """Dias lunes-viernes estrictamente entre ``previous`` y ``latest``."""
    days: list[date] = []
    day = previous + timedelta(days=1)
    while day < latest:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def missing_sessions(
    db: Session, company: Company | None, previous: date, latest: date
) -> list[date]:
    """Sesiones de la bolsa de ``company`` sin cierre suyo entre dos cierres.

    Lista vacia = los dos cierres son sesiones consecutivas.
    """
    gap = weekdays_between(previous, latest)
    if not gap:
        return []
    group = _exchange_group(company.exchange if company is not None else None)
    if not group or company is None:
        return gap
    peers = (
        select(MarketPrice.date)
        .join(Company, Company.id == MarketPrice.company_id)
        .where(Company.exchange.in_(group), MarketPrice.company_id != company.id)
    )
    traded = set(db.scalars(peers.where(MarketPrice.date.in_(gap)).distinct()).all())
    if traded:
        return sorted(traded)
    # Festivo solo si la bolsa tiene otros valores con cierre en AMBAS fechas.
    bound_dates = peers.where(MarketPrice.date.in_([previous, latest])).subquery()
    bounds = db.scalar(select(func.count(func.distinct(bound_dates.c.date))))
    if bounds == 2 and len(gap) <= MAX_HOLIDAY_WEEKDAYS:
        return []
    return gap
