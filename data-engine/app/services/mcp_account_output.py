"""Contratos MCP aditivos para datos de cuenta: describen el cable existente."""

from __future__ import annotations


def _object(**fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields)}


def _array(items: dict, **metadata: object) -> dict:
    return {"type": "array", "items": items, **metadata}


def _nullable(types: str, description: str) -> dict:
    return {"type": [types, "null"], "description": description}


_TEXT = {"type": "string"}
_INT = {"type": "integer"}
_COUNT = {"type": "integer", "minimum": 0}
_DATE = {"type": "string", "format": "date"}
_ALLOC_VALUE = {"type": ["string", "number"]}

_NEWS = _object(
    ticker=_nullable("string", "Null si el evento no está vinculado a una empresa."),
    title=_nullable("string", "Titular registrado, acotado a 300 caracteres."),
    date=_nullable("string", "Fecha/hora registrada del evento; no indica cuándo se verificó."),
    source=_TEXT,
    url=_nullable("string", "Enlace original si consta; no se inventa una fuente si falta."),
    summary=_nullable("string", "Resumen registrado, acotado a 400 caracteres; no es el documento original."),
    event_type=_TEXT,
    materiality_score={**_INT, "description": "Puntuación registrada; no equivale a confianza en la fuente."},
    impact_direction=_TEXT,
    affected_thesis={"type": "boolean"},
)

ACCOUNT_OUTPUT_SCHEMAS = {
    "consultar_cartera": _object(
        positions=_array(_object(
            ticker=_TEXT,
            quantity={"type": "number", "description": "Unidades de la posición; negativa en un corto."},
            market_value_base=_nullable("number", "Valor almacenado en base_currency; null no es cero."),
            base_currency=_TEXT,
            as_of=_nullable("string", "Fecha de referencia registrada."),
        ), maxItems=100),
        count={**_COUNT, "description": "Número de posiciones devueltas, como máximo 100."},
        total_market_value_base={
            "type": "number",
            "description": "Suma de los importes disponibles de las filas devueltas, sin convertir divisas ni añadir "
                           "efectivo. No es un valor total comparable si hay divisas mixtas o valores ausentes.",
        },
    ),
    "consultar_efectivo": _object(cash=_array(_object(
        currency=_TEXT,
        balance={"type": "number", "description": "Saldo registrado en currency; no está convertido."},
        settled_cash={"type": "number", "description": "Efectivo liquidado en currency, distinto del saldo total."},
        as_of=_DATE,
    ), maxItems=20)),
    "consultar_plan_inversion": _object(
        plans=_array(_object(
            monthly_contribution={"type": "number"},
            currency=_nullable("string", "Divisa de la aportación; null en planes antiguos sin divisa registrada."),
            start_date=_DATE,
            horizon_years=_INT,
            status={"type": "string", "const": "active"},
            target_allocations=_array({
                "type": "object",
                "description": "Pesos tal como se registraron: no se convierten ni se normalizan.",
                "properties": dict.fromkeys(("ticker", "symbol", "name", "weight", "target_weight", "percent", "percentage"), _ALLOC_VALUE),
            }, maxItems=30),
        ), maxItems=10),
        note=_TEXT,
    ),
    "consultar_dca": _object(
        dca=_array(_object(
            ticker=_TEXT,
            level=_INT,
            previous_level=_nullable("integer", "Sin nivel previo cuando no consta."),
            status=_TEXT,
            period={"type": "string", "description": "Periodo registrado de la señal, normalmente AAAA-MM."},
            signal_date=_DATE,
            close={"type": "number", "description": "Cierre asentado de referencia, no cotización en directo."},
            currency=_nullable("string", "Divisa del cierre, si consta."),
            level_prices={"type": "object", "description": "Precios por código de nivel."},
            evaluated_at=_TEXT,
        ), maxItems=200),
        note=_TEXT,
    ),
    "consultar_dca_resumen": _object(
        by_level=_array(_object(level=_INT, companies=_COUNT)),
        total={**_COUNT, "description": "Suma de todos los grupos, no el tamaño de la lista detallada."},
        note=_TEXT,
    ),
    "consultar_noticias_empresa": _object(ticker=_TEXT, news=_array(_NEWS, maxItems=30)),
    "consultar_noticias_recientes": _object(news=_array(_NEWS, maxItems=50)),
}
