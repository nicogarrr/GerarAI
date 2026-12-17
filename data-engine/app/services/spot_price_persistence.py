"""Actualizar solo fotos spot en la ranura compartida con el cierre diario."""

from decimal import Decimal

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.models import MarketPrice
from app.services.canonical_close import (
    OFFICIAL_CLOSE_SOURCES,
    SOURCE_EDGE_WHITESPACE,
    is_official_close_source,
)


def preserves_daily_bar(row: MarketPrice) -> bool:
    # Una barra legacy puede traer un ajuste real aunque no esté en la
    # serie canónica. Tampoco se mezcla ni se borra para guardar un spot.
    return is_official_close_source(row.source) or row.adj_close is not None


def update_spot_price(
    db: Session, row: MarketPrice, *, price: Decimal, source: str,
    volume: int | None, quote_currency: str | None,
) -> bool:
    # La guarda también va en SQL: un sync oficial concurrente puede ocupar
    # esta ranura entre el SELECT del escritor y el UPDATE de su spot.
    if is_official_close_source(source):
        return False
    source_label = func.coalesce(MarketPrice.source, "")
    if db.get_bind(mapper=MarketPrice).dialect.name == "postgresql":
        # PostgreSQL usa btrim para un conjunto explícito; C evita que lower
        # trate una letra ASCII de forma diferente según el locale de la BD.
        normalized_source = func.lower(func.btrim(source_label, SOURCE_EDGE_WHITESPACE).collate("C"))
    else:  # SQLite (tests/local): lower solo transforma ASCII.
        normalized_source = func.lower(func.trim(source_label, SOURCE_EDGE_WHITESPACE))
    statement = (
        update(MarketPrice)
        .where(
            MarketPrice.id == row.id,
            MarketPrice.adj_close.is_(None),
            ~normalized_source.in_(OFFICIAL_CLOSE_SOURCES),
            MarketPrice.quote_currency == row.quote_currency,
        )
        .values(
            close=price,
            source=source,
            adj_close=None,
            quote_currency=quote_currency,
            volume=MarketPrice.volume if volume is None else volume,
        )
        .returning(MarketPrice.id)
        .execution_options(synchronize_session="fetch")
    )
    return db.execute(statement).scalar_one_or_none() is not None
