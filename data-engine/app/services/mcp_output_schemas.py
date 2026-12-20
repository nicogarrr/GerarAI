"""Schemas for MCP's existing structuredContent. No projection or permission changes."""

from __future__ import annotations

_TEXT = {"type": "string"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_NUM = {"type": "number"}
_OPT_TEXT = {"type": ["string", "null"]}
_OPT_INT = {"type": ["integer", "null"]}
_OPT_NUM = {"type": ["number", "null"]}


def _array(items: dict) -> dict:
    return {"type": "array", "items": items}


def _object(properties: dict, *, optional: tuple[str, ...] = ()) -> dict:
    # Do not freeze new additive output fields. Only guarantee what today's
    # handler actually returns, including specifically nullable fields.
    return {
        "type": "object",
        "properties": properties,
        "required": [key for key in properties if key not in optional],
        "additionalProperties": True,
    }


def _nullable_object(properties: dict) -> dict:
    return {**_object(properties), "type": ["object", "null"]}


_COMPANY = dict.fromkeys(("ticker", "name", "exchange", "currency", "sector", "industry"), _TEXT)
_CLOSE = {
    "ticker": _TEXT,
    "price": {**_OPT_NUM, "description": "Cierre histórico registrado; null si no hay dato. No es precio en vivo."},
    "currency": _OPT_TEXT,
    "date": {**_OPT_TEXT, "format": "date"},
    "source": _OPT_TEXT,
    "registered_at": {**_OPT_TEXT, "description": "Marca de registro, no fecha del cierre."},
}
_SCENARIO_VALUES = dict.fromkeys(
    ("bear_value", "base_value", "bull_value", "expected_value", "margin_of_safety"), _OPT_NUM,
)
_THESIS = {
    "ticker": _TEXT, "version": _INT, "status": _TEXT, "rating": _TEXT, "executive_summary": _OPT_TEXT,
    "current_price_at_thesis": {**_OPT_NUM, "description": "Precio registrado al generar la tesis."},
    **_SCENARIO_VALUES,
    "scenario_probabilities": {
        "type": ["object", "null"],
        "description": "Probabilidades registradas; no garantiza que estén reconciliadas.",
    },
    "data_confidence_score": _INT, "source_coverage_score": _INT, "updated_at": _OPT_TEXT, "note": _TEXT,
}
_SAVE_SCREEN = {
    "name": _TEXT, "description": _OPT_TEXT, "criteria_count": _INT, "active": _BOOL,
    "alerts_enabled": _BOOL, "last_run_at": _OPT_TEXT,
}
_FILTER = _object({
    "sector_terms": _array(_TEXT), "exchange_terms": _array(_TEXT), "currency": _OPT_TEXT,
    "price_min": _OPT_NUM, "price_max": _OPT_NUM, "limit": _INT, "understood": _array(_TEXT),
    "metric_filters": _array(_object({"metric": _TEXT, "operator": _TEXT, "value": _NUM, "percent": _BOOL})),
})
_SCREEN_RESULT = _object({
    "filters": {**_FILTER, "description": "Filtros realmente interpretados; compruébalos antes de usar el resultado."},
    "candidates": _INT,
    "excluded_without_metric_data": _INT,
    "count": _INT,
    "results": _array(_object({
        **_COMPANY, "price": _OPT_NUM, "price_date": _OPT_TEXT,
        "metrics": {
            "type": "object",
            "additionalProperties": _object({"value": _NUM, "unit": _OPT_TEXT, "period": _OPT_TEXT, "source": _TEXT}),
        },
    })),
    "note": _TEXT,
})

OUTPUT_SCHEMAS = {
    "consultar_empresas": _object({"companies": _array(_object(_COMPANY))}),
    "consultar_empresa": _object({**_COMPANY, "latest_close": _nullable_object(_CLOSE)}),
    "consultar_ultimo_cierre": _object(_CLOSE, optional=("currency", "registered_at")),
    "consultar_historico_precios": _object({"ticker": _TEXT, "closes": _array(_object(_CLOSE))}),
    "consultar_variacion_precio": _object({
        "ticker": _TEXT, "change_percent": _OPT_NUM, "days_requested": _INT,
        "latest": _object(_CLOSE), "reference": _object(_CLOSE), "note": _TEXT,
    }, optional=("days_requested", "latest", "reference", "note")),
    "comparar_empresas": _object({
        "companies": _array(_object({**_COMPANY, "latest_close": _nullable_object(_CLOSE), "change_30d_percent": _OPT_NUM})),
        "note": _TEXT,
    }),
    "consultar_valoracion": _object({
        "ticker": _TEXT, "name": _TEXT, "currency": _TEXT, "latest_close": _nullable_object(_CLOSE),
        "valuation_level": _nullable_object({
            "level": _INT, "status": _TEXT, "period": _OPT_TEXT, "signal_date": _OPT_TEXT, "close": _OPT_NUM,
            "fair_value": _OPT_NUM, "margin": _OPT_NUM, "fair_value_source": _OPT_TEXT, "evaluated_at": _OPT_TEXT,
        }),
        "thesis_scenarios": _nullable_object({**_SCENARIO_VALUES, "rating": _TEXT, "thesis_version": _INT}),
        "note": _TEXT,
    }),
    "consultar_tesis": {
        "type": "object",
        "oneOf": [
            _object({**_THESIS, "hypothesis": _OPT_TEXT, "invalidation_criteria": {"type": ["array", "null"]}}),
            _object({"ticker": _TEXT, "thesis": {"type": "null"}, "note": _TEXT}),
        ],
    },
    "consultar_tesis_historial": _object({"ticker": _TEXT, "versions": _array(_object(_THESIS))}),
    "screener_empresas": _SCREEN_RESULT,
    "screener_lenguaje_natural": _SCREEN_RESULT,
    "consultar_screens_guardados": _object({"screens": _array(_object(_SAVE_SCREEN))}),
    "consultar_screen_resultados": _object({
        "screen": _TEXT,
        "matches": _array(_object({**_COMPANY, "first_matched_at": _OPT_TEXT, "last_matched_at": _OPT_TEXT})),
    }),
    "consultar_watchlist": _object({
        "watchlist": _array(_object({"ticker": _TEXT, "company": _OPT_TEXT, "since": _OPT_TEXT})),
        "count": {**_INT, "description": "Número de filas de esta página, no el total."},
        "limit": _INT, "offset": _INT, "has_more": _BOOL,
        "next_offset": {**_OPT_INT, "description": "Usar como offset para la siguiente página; null si no hay más."},
    }),
}
