"""Servidor MCP de solo lectura (patron OpenBB/Ghostfolio/Wealthfolio).

Superficie deliberadamente minima: herramientas de lectura sobre el maestro
de empresas y los cierres registrados, con campos en lista blanca. No hay
ninguna herramienta de escritura ni de administracion: cualquier nombre fuera
de la lista blanca se rechaza, incluidos intentos tipo ``create_*``,
``update_*`` o ``delete_*``. La cartera solo existe como herramienta si el
operador la habilita aparte y declara el tenant autorizado; sin esa doble
condicion la herramienta ni se anuncia ni responde.

Este modulo no autentica: la ruta (app/api/routes/mcp_readonly.py) aplica el
flag, el token y el limite de ritmo antes de despachar. Aqui solo se valida
la forma JSON-RPC y los argumentos, y se lee la BD.
"""

from __future__ import annotations

import re
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.entities import Company, MarketPrice, Position
from app.services.mcp_solo_lectura import ErrorHerramienta, Herramienta, RegistroMCP

_TICKER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-^=]{0,19}$")

# Etiquetas visibles de las fuentes registradas en market_prices.source.
# Una fuente no catalogada no se expone en crudo (podria ser un identificador
# interno): se declara como registrada sin nombre comercial verificado.
_SOURCE_LABELS = {
    "yfinance": "Yahoo Finance",
    "yahoo_finance": "Yahoo Finance",
    "yahoo_finance_intraday": "Yahoo Finance",
    "finnhub": "Finnhub",
    "fmp": "Financial Modeling Prep",
    "sec": "SEC EDGAR",
    "edgar": "SEC EDGAR",
}


def source_label(raw: str | None) -> str:
    return _SOURCE_LABELS.get((raw or "").strip().lower(), "Fuente registrada")


def _invalid(message: str) -> ErrorHerramienta:
    return ErrorHerramienta(-32602, message)


def _ticker(arguments: dict) -> str:
    value = arguments.get("ticker")
    if not isinstance(value, str) or not _TICKER_RE.match(value.strip()):
        raise _invalid("Argumento 'ticker' no valido")
    return value.strip().upper()


def _limit(arguments: dict, *, default: int, maximum: int) -> int:
    value = arguments.get("limit", default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _invalid("Argumento 'limit' no valido")
    return min(value, maximum)


def _number(value: Decimal | float | int | None) -> float | None:
    return float(value) if value is not None else None


def _company_payload(company: Company) -> dict:
    # Lista blanca: ni ISIN, ni CIK, ni notas internas de listado.
    return {
        "ticker": company.ticker,
        "name": company.name,
        "exchange": company.exchange,
        "currency": company.currency,
        "sector": company.sector,
        "industry": company.industry,
    }


def _find_company(db: Session, ticker: str) -> Company:
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        raise _invalid("Empresa no encontrada en el maestro")
    return company


def _close_payload(company: Company, row: MarketPrice) -> dict:
    return {
        "ticker": company.ticker,
        "price": _number(row.close),
        "currency": row.quote_currency or company.currency,
        "date": row.date.isoformat() if row.date else None,
        "source": source_label(row.source),
        "registered_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def search_companies(db: Session, arguments: dict) -> dict:
    query = arguments.get("query")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 80:
        raise _invalid("Argumento 'query' no valido")
    limit = _limit(arguments, default=10, maximum=20)
    needle = f"%{query.strip()}%"
    rows = db.scalars(
        select(Company)
        .where(or_(Company.ticker.ilike(needle), Company.name.ilike(needle)))
        .order_by(Company.ticker)
        .limit(limit)
    ).all()
    return {"companies": [_company_payload(company) for company in rows]}


def get_company(db: Session, arguments: dict) -> dict:
    return _company_payload(_find_company(db, _ticker(arguments)))


def get_latest_close(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    row = db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id, MarketPrice.close > 0)
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )
    if row is None:
        return {"ticker": company.ticker, "price": None, "date": None, "source": None}
    return _close_payload(company, row)


def get_price_history(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=30, maximum=60)
    rows = db.scalars(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id, MarketPrice.close > 0)
        .order_by(MarketPrice.date.desc())
        .limit(limit)
    ).all()
    return {"ticker": company.ticker, "closes": [_close_payload(company, row) for row in rows]}


def get_portfolio_summary(db: Session, tenant_id: int) -> dict:
    """Resumen de cartera del tenant autorizado en servidor, sin costes.

    Solo se llama con el doble permiso (flag de cartera + tenant declarado);
    el cliente no puede elegir tenant: no es un argumento de la herramienta.
    """
    rows = db.execute(
        select(Position, Company)
        .join(Company, Company.id == Position.company_id)
        .where(Position.tenant_id == tenant_id, Position.quantity != 0)
        .order_by(Company.ticker)
        .limit(100)
    ).all()
    positions = [
        {
            "ticker": company.ticker,
            "quantity": _number(position.quantity),
            "market_value_base": _number(position.market_value_base),
            "base_currency": position.base_currency,
            "as_of": position.as_of.isoformat() if position.as_of else None,
        }
        for position, company in rows
    ]
    return {"positions": positions, "count": len(positions)}


def _schema(properties: dict, required: list[str]) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


_TICKER_SCHEMA = _schema({"ticker": {"type": "string", "maxLength": 20}}, ["ticker"])


def build_registry(db: Session, *, portfolio_tenant_id: int | None) -> RegistroMCP:
    """Registro de herramientas de lectura sobre la BD, listo para despachar.

    La cartera solo se registra con el doble permiso del operador (flag de
    cartera + tenant declarado en servidor): sin el, la herramienta ni se
    anuncia ni responde, y el cliente nunca elige cuenta.
    """
    registro = RegistroMCP()
    registro.registrar(Herramienta(
        "consultar_empresas",
        "Busca empresas del maestro por ticker o nombre. Solo lectura.",
        lambda args: search_companies(db, args),
        esquema=_schema(
            {
                "query": {"type": "string", "maxLength": 80},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            ["query"],
        ),
    ))
    registro.registrar(Herramienta(
        "consultar_empresa",
        "Ficha basica de una empresa del maestro. Solo lectura.",
        lambda args: get_company(db, args),
        esquema=_TICKER_SCHEMA,
    ))
    registro.registrar(Herramienta(
        "consultar_ultimo_cierre",
        "Ultimo cierre registrado con su fecha y fuente. Solo lectura.",
        lambda args: get_latest_close(db, args),
        esquema=_TICKER_SCHEMA,
    ))
    registro.registrar(Herramienta(
        "consultar_historico_precios",
        "Cierres registrados recientes con fecha y fuente. Solo lectura.",
        lambda args: get_price_history(db, args),
        esquema=_schema(
            {
                "ticker": {"type": "string", "maxLength": 20},
                "limit": {"type": "integer", "minimum": 1, "maximum": 60},
            },
            ["ticker"],
        ),
    ))
    if portfolio_tenant_id is not None:
        def cartera(args: dict) -> dict:
            if args:
                raise _invalid("La herramienta no admite argumentos")
            return get_portfolio_summary(db, portfolio_tenant_id)

        registro.registrar(Herramienta(
            "consultar_cartera",
            "Resumen de la cartera autorizada en servidor. Solo lectura.",
            cartera,
        ))
    return registro
