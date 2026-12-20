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
        "ticker": _TEXT,
        "change_percent": {**_OPT_NUM, "description": (
            "Variación porcentual (10 = 10 %), ajustada por subunidades de la misma moneda, sin FX. "
            "Null si faltan cierres o si sus unidades no permiten compararlos."
        )},
        "days_requested": _INT,
        "latest": _object(_CLOSE), "reference": _object(_CLOSE), "note": _TEXT,
    }, optional=("days_requested", "latest", "reference", "note")),
    "comparar_empresas": _object({
        "companies": _array(_object({
            **_COMPANY,
            "latest_close": _nullable_object(_CLOSE),
            "change_30d_percent": {**_OPT_NUM, "description": (
                "Variación porcentual a 30 días (10 = 10 %); null si no hay cierres comparables."
            )},
        })),
        "note": _TEXT,
    }),
    "consultar_valoracion": _object({
        "ticker": _TEXT,
        "name": _TEXT,
        "currency": {**_TEXT, "description": (
            "Divisa de la ficha de empresa, no prueba la unidad del cierre ni la moneda de importes históricos."
        )},
        "latest_close": {**_nullable_object(_CLOSE), "description": (
            "Último cierre registrado, con su propia unidad currency y fecha de mercado date. "
            "No tiene por qué ser el cierre que se usó al guardar el nivel o la tesis."
        )},
        "valuation_level": {**_nullable_object({
            "level": _INT,
            "status": _TEXT,
            "period": _OPT_TEXT,
            "signal_date": {**_OPT_TEXT, "description": "Fecha de la señal guardada, no cotización en vivo."},
            "close": {**_OPT_NUM, "description": "Cierre registrado que se usó para el margen de este nivel."},
            "fair_value": {**_OPT_NUM, "description": "Valor justo registrado que se usó para este nivel."},
            "margin": {**_OPT_NUM, "description": "Fracción (0.25 = 25 %), no porcentaje; (valor justo - cierre) / valor justo."},
            "fair_value_source": {**_OPT_TEXT, "description": "Origen registrado del valor justo, no fuente del cierre."},
            "evaluated_at": {**_OPT_TEXT, "description": "Marca de evaluación del nivel, no fecha de mercado del último cierre."},
        }), "description": (
            "Nivel guardado de la cuenta; null si no existe. Este bloque no declara la moneda de sus importes."
        )},
        "thesis_scenarios": {**_nullable_object({
            **_SCENARIO_VALUES,
            "margin_of_safety": {**_OPT_NUM, "description": "Margen guardado en la tesis como fracción (0.25 = 25 %)."},
            "rating": _TEXT,
            "thesis_version": _INT,
        }), "description": (
            "Escenarios de la última tesis publicada de la cuenta; null si no existe. "
            "No declara la moneda de los escenarios; no la infieras de currency ni mezcles con el cierre."
        )},
        "note": _TEXT,
    }),
    "consultar_tesis": {
        "type": "object",
        "oneOf": [
            _object({
                **_THESIS, "hypothesis": _OPT_TEXT, "invalidation_criteria": {"type": ["array", "null"]},
                "official_evidence": _object({
                    "baseline": {"enum": ["recorded", "not_recorded"],
                                 "description": "Foto de hechos oficiales al generar esta versión, no datos de hoy."},
                    "sources": _array(_object({
                        "source_type": _TEXT, "fact_count": _INT, "latest_filed": {**_OPT_TEXT, "format": "date"},
                    })),
                }),
            }),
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

_METRIC_BASE = {"value": _OPT_NUM, "unit": _TEXT, "period": _TEXT, "fiscal_year": _OPT_INT}
_PAGE = {
    "total": _INT, "returned": _INT, "limit": _INT, "offset": _INT,
    "has_more": _BOOL, "next_offset": _OPT_INT,
}
_PUBLICATION = {
    "id": _INT, "title": _TEXT, "ticker": _OPT_TEXT, "summary": _TEXT, "author": _OPT_TEXT,
    "author_following": _BOOL, "author_profile_public": _BOOL, "visibility": _TEXT,
    "price_cents": _OPT_INT, "currency": _TEXT, "paywall_status": _OPT_TEXT,
    "version": _INT, "mine": _BOOL, "can_read_full": _BOOL, "adopted": _BOOL,
    "adopted_version": _OPT_INT, "update_available": _BOOL, "corrections_count": _INT,
    "like_count": _INT, "my_like": _BOOL, "comment_count": _INT, "fork_count": _INT,
    "forked_from_publication_id": _OPT_INT, "forked_from_author": _OPT_TEXT, "updated_at": _OPT_TEXT,
}
_SOURCE_LINK = {"source": _TEXT, "api_path": _TEXT}
def _rows(key: str, properties: dict, **extra: dict) -> dict:
    return _object({key: _array(_object(properties)), **extra})


OUTPUT_SCHEMAS.update({
    "consultar_sectores": _rows("sectors", {"sector": _TEXT, "companies": _INT}),
    "consultar_bolsas": _rows("exchanges", {"exchange": _TEXT, "currency": _TEXT, "companies": _INT}),
    "consultar_resultados_proximos": _rows("earnings", {
        "ticker": _TEXT, "date": _OPT_TEXT, "session": _OPT_TEXT, "fiscal_label": _OPT_TEXT,
        "confirmed": {"type": ["boolean", "null"]}, "source": _TEXT,
    }),
    "consultar_moat": _rows("moat", {
        "type": _TEXT, "strength": _INT, "trend": _TEXT, "persistence": _TEXT,
        "confidence": _OPT_NUM, "status": _TEXT, "updated_at": _OPT_TEXT,
    }, ticker=_TEXT, note=_TEXT),
    "consultar_alertas": _rows("alerts", {
        "ticker": _OPT_TEXT, "severity": _TEXT, "type": _TEXT, "title": _OPT_TEXT, "message": _OPT_TEXT,
        "status": _TEXT, "created_at": _OPT_TEXT, "last_triggered_at": _OPT_TEXT,
    }),
    "consultar_reglas_alerta": _rows("rules", {
        "ticker": _TEXT, "name": _TEXT, "type": _TEXT, "severity": _TEXT, "active": _BOOL,
        "last_triggered_at": _OPT_TEXT, "trigger_count": _INT, "last_value": _OPT_TEXT,
    }),
    "consultar_metricas_empresa": _rows("metrics", {
        **_METRIC_BASE, "metric": _TEXT, "confidence": _OPT_NUM,
    }, ticker=_TEXT),
    "consultar_metrica": _rows("values", {
        **_METRIC_BASE, "fiscal_quarter": _OPT_TEXT, "status": _TEXT,
    }, ticker=_TEXT, metric=_TEXT),
    "consultar_financieros": _rows("facts", {
        **_METRIC_BASE, "metric": _TEXT, "is_reported": _BOOL, "filed": _OPT_TEXT, "confidence": _OPT_NUM,
    }, ticker=_TEXT),
    "consultar_dividendos": _rows("dividends", {
        "ex_date": _OPT_TEXT, "pay_date": _OPT_TEXT, "amount": _OPT_NUM, "currency": _TEXT, "source": _TEXT,
    }, ticker=_TEXT),
    "consultar_catalizadores": _rows("catalysts", {
        "title": _OPT_TEXT, "due_date": _OPT_TEXT, "type": _TEXT, "materiality_score": _INT, "status": _TEXT,
    }, ticker=_TEXT),
    "consultar_promesas_directivos": _rows("promises", {
        "promise": _OPT_TEXT, "promise_date": _OPT_TEXT, "expected_period": _TEXT, "metric": _OPT_TEXT,
        "target_value": _OPT_NUM, "actual_value": _OPT_NUM, "unit": _OPT_TEXT, "status": _TEXT,
    }, ticker=_TEXT),
    "consultar_seguimiento_tesis": _rows("watch_items", {
        "kind": _TEXT, "label": _OPT_TEXT, "expected_window": _OPT_TEXT, "state": _TEXT, "materiality_score": _INT,
    }, ticker=_TEXT),
    "consultar_pares": _rows("peers", {**_COMPANY, "score": _OPT_NUM}, ticker=_TEXT),
    "consultar_insiders": _rows("insider_transactions", {
        **dict.fromkeys(("insider", "role", "code", "acquired_disposed", "date", "source_url"), _OPT_TEXT),
        **dict.fromkeys(("shares", "price", "value"), _OPT_NUM), "rule_10b5_1": _BOOL,
    }, ticker=_TEXT),
    "consultar_propicks": _object({
        "run": _nullable_object({
            "id": _INT, "as_of": _OPT_TEXT, "status": _TEXT, "funnel_version": _TEXT, "universe_size": _INT,
            "passed_count": _INT, "top_n": _INT, "shared": _BOOL,
        }),
        "picks": _array(_object({
            "rank": _OPT_INT, "ticker": _TEXT, "name": _TEXT, "sector": _TEXT, "currency": _TEXT,
            "score": _OPT_NUM, "metrics": {"type": "object"}, "coverage": {"type": "object"},
            "api_path": _TEXT, "thesis_api_path": _TEXT, "valuation_api_path": _TEXT,
        })),
        **_PAGE, "shared": _BOOL, "note": _TEXT, **_SOURCE_LINK,
    }),
    "consultar_comunidad": _rows("items", _PUBLICATION, paywall_status=_TEXT, **_PAGE, **_SOURCE_LINK),
    "consultar_tesis_comunidad": _object({
        **_PUBLICATION,
        "corrections": _array(_object({
            "id": _INT, "kind": _TEXT, "claim_excerpt": _TEXT, "correction": _TEXT,
            "citation": {"type": "object"}, "status": _TEXT, "created_at": _OPT_TEXT,
        })),
        "chunk_count": _INT, "content": _OPT_TEXT, "content_truncated": _BOOL, **_SOURCE_LINK,
    }),
})
