"""Published response documentation for the public v1 API.

These models are the *contract* served by ``GET /api/v1/openapi.json``:
every v1 operation declares one of the ``*Response`` envelopes below as
its 200 schema, so a client generated from the document gets typed
fields instead of an untyped ``{data, meta}`` blob. They mirror the
payload builders in ``app.services.public_api`` field by field; the
contract test (``tests/test_public_api_openapi_contract.py``) fails if
an operation loses its schema, an example, or a documented error.

Free-form JSON blocks (thesis catalysts, screener criteria, ProPicks
metrics) are typed as ``JsonValue`` on purpose: their inner shape is
owned by the producing subsystem and may grow keys without breaking
v1, but the field itself, its nullability and its meaning are fixed.
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JsonValue = dict[str, Any] | list[Any] | str | float | int | bool | None

Scope = Literal[
    "research:read",
    "valuation:read",
    "thesis:read",
    "portfolio:read",
    "watchlist:read",
    "screener:read",
    "community:read",
]


class PublicV1Meta(BaseModel):
    request_id: str = Field(
        description="Identificador de la petición; el mismo valor va en X-Request-Id.",
        examples=["0123456789abcdef"],
    )


class _Envelope(BaseModel):
    """{data, meta} success envelope shared by every v1 operation."""

    meta: PublicV1Meta


# --- /me -------------------------------------------------------------------


class PublicApiKey(BaseModel):
    id: int
    name: str
    prefix: str = Field(description="Prefijo público de la clave; nunca el secreto.")
    scopes: list[Scope]
    rate_limit_per_minute: int = Field(ge=1)
    created_at: str | None
    last_used_at: str | None
    expires_at: str | None
    revoked_at: str | None
    active: bool


class PublicMe(BaseModel):
    key: PublicApiKey
    scopes: list[Scope]
    docs: Literal["/developers"]
    openapi: Literal["/api/v1/openapi.json?format=raw"]


class PublicMeResponse(_Envelope):
    data: PublicMe

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "key": {
                "id": 7, "name": "Mi script", "prefix": "gerar_live_ab12cd34",
                "scopes": ["research:read", "valuation:read"],
                "rate_limit_per_minute": 60,
                "created_at": "2026-12-01T10:00:00+00:00",
                "last_used_at": None, "expires_at": None,
                "revoked_at": None, "active": True,
            },
            "scopes": ["research:read", "valuation:read"],
            "docs": "/developers", "openapi": "/api/v1/openapi.json?format=raw",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Companies -------------------------------------------------------------


class PublicCompany(BaseModel):
    ticker: str
    name: str | None
    exchange: str | None
    currency: str | None
    sector: str | None
    industry: str | None
    country: str | None
    isin: str | None
    company_type: str | None
    valuation_model: str | None
    delisted_at: str | None
    updated_at: str | None
    source: Literal["GerarAI"]
    api_path: str


_COMPANY_EXAMPLE = {
    "ticker": "MSFT", "name": "Microsoft", "exchange": "NASDAQ",
    "currency": "USD", "sector": "Technology", "industry": "Software",
    "country": "US", "isin": "US5949181045", "company_type": "operating",
    "valuation_model": "dcf", "delisted_at": None,
    "updated_at": "2026-12-15T08:00:00+00:00", "source": "GerarAI",
    "api_path": "/api/v1/companies/MSFT",
}


class PublicCompanyResponse(_Envelope):
    data: PublicCompany

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": _COMPANY_EXAMPLE, "meta": {"request_id": "0123456789abcdef"},
    }})


class PublicCompaniesPage(BaseModel):
    companies: list[PublicCompany]
    total: int = Field(ge=0, description="Coincidencias totales, no solo esta página.")
    returned: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None = Field(
        description="Offset de la página siguiente; null si no queda otra.")


class PublicCompaniesResponse(_Envelope):
    data: PublicCompaniesPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "companies": [_COMPANY_EXAMPLE], "total": 1, "returned": 1,
            "limit": 50, "offset": 0, "has_more": False, "next_offset": None,
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Valuation / thesis ----------------------------------------------------


class PublicThesisValuation(BaseModel):
    version: int
    rating: str | None
    current_price: float | None = Field(description="Precio guardado en la tesis; no es una cotización en directo. null si no consta.")
    price_currency: str | None = Field(description="Moneda registrada de la cotización usada; null si se desconoce.")
    price_as_of: str | None = Field(description="Fecha de esa cotización (AAAA-MM-DD); no es la fecha de edición.")
    value_currency: str | None = Field(description="Moneda registrada de los escenarios por acción de la tesis.")
    bear_value: float | None
    base_value: float | None
    bull_value: float | None
    expected_value: float | None = Field(description="Valor esperado almacenado, no recalculado por la API; null si no consta.")
    margin_of_safety: float | None = Field(
        description="Fracción (0.25 = 25 %), no porcentaje.")
    scenario_probabilities: JsonValue = Field(
        description="Probabilidades guardadas; pueden faltar o no cuadrar. No se validan ni se renormalizan en este endpoint.")
    updated_at: str | None


class PublicModelOutput(BaseModel):
    scenario: str
    model_type: str | None
    value_per_share: float | None
    value_currency: str | None = Field(description="Moneda registrada de value_per_share para este resultado.")
    equity_value: float | None = Field(description="Valor del patrimonio del modelo, no valor por acción.")
    margin_of_safety: float | None
    updated_at: str | None


class PublicValuation(BaseModel):
    ticker: str
    name: str | None
    currency: str | None = Field(
        description="Moneda de escenarios de la tesis o, si no hay tesis, de los resultados cuando coinciden; null si no consta.")
    company_currency: str | None = Field(description="Moneda de la ficha de empresa; no denomina la valoración ni su cotización.")
    source: Literal["GerarAI"]
    api_path: str
    thesis: PublicThesisValuation | None = Field(
        default=None, description="Ausente si solo hay salidas del modelo.")
    model_outputs: list[PublicModelOutput] | None = Field(
        default=None, description="Ausente si solo hay tesis publicada.")


class PublicValuationResponse(_Envelope):
    data: PublicValuation

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "ticker": "MSFT", "name": "Microsoft", "currency": "USD", "company_currency": "USD",
            "source": "GerarAI",
            "api_path": "/api/v1/companies/MSFT/valuation",
            "thesis": {
                "version": 3, "rating": "buy", "current_price": 500.0,
                "price_currency": "USD", "price_as_of": "2026-12-14", "value_currency": "USD",
                "bear_value": 380.0, "base_value": 560.0, "bull_value": 680.0,
                "expected_value": 554.0, "margin_of_safety": 0.09747,
                "scenario_probabilities": {"bear": 0.2, "base": 0.55, "bull": 0.25},
                "updated_at": "2026-12-15T08:00:00+00:00",
            },
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


class PublicThesisScores(BaseModel):
    data_confidence: float | None
    source_coverage: float | None
    red_team: float | None
    valuation_risk: float | None


class PublicThesis(BaseModel):
    ticker: str
    name: str | None
    version: int
    status: str
    rating: str | None = Field(description="Veredicto guardado de esa versión publicada, no una recomendación actual.")
    executive_summary: str | None
    hypothesis: str | None
    catalysts: JsonValue
    invalidation_criteria: JsonValue
    scenario_probabilities: JsonValue
    scores: PublicThesisScores
    updated_at: str | None
    source: Literal["GerarAI"]
    api_path: str
    markdown: str | None = Field(
        default=None,
        description="Solo con include_markdown=true; ausente en caso contrario.")


class PublicThesisResponse(_Envelope):
    data: PublicThesis

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "ticker": "MSFT", "name": "Microsoft", "version": 3,
            "status": "published", "rating": "buy",
            "executive_summary": "Resumen ejecutivo de la tesis.",
            "hypothesis": "La nube sigue creciendo a doble dígito.",
            "catalysts": ["Resultados trimestrales"],
            "invalidation_criteria": ["Caída sostenida del margen"],
            "scenario_probabilities": {"bear": 0.2, "base": 0.55, "bull": 0.25},
            "scores": {"data_confidence": 0.9, "source_coverage": 0.8,
                       "red_team": 0.7, "valuation_risk": 0.3},
            "updated_at": "2026-12-15T08:00:00+00:00", "source": "GerarAI",
            "api_path": "/api/v1/companies/MSFT/thesis",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Portfolio -------------------------------------------------------------


class PublicPortfolioPosition(BaseModel):
    ticker: str
    nombre: str | None
    cantidad: float
    valor_eur: float | None = Field(
        default=None, description="Ausente si la posición no tiene valor en EUR.")
    peso_pct: float | None = Field(
        default=None,
        description="Peso sobre la base bruta; solo si todas las posiciones tienen valor.")
    tesis_id: str | None = Field(
        default=None, description="Id de tu tesis publicada, si existe.")


class PublicPortfolio(BaseModel):
    version: Literal[1]
    posiciones: list[PublicPortfolioPosition] = Field(description="Primeras 200 posiciones con cantidad distinta de cero como máximo, en orden estable.")
    posiciones_truncadas: Literal[True] | None = Field(
        default=None, description="Presente y verdadero si no se han devuelto todas las posiciones.")
    posiciones_totales: int | None = Field(
        default=None, description="Número total de posiciones con cantidad distinta de cero cuando se trunca el detalle.")
    valor_total_eur: float | None = Field(
        default=None,
        description="Total neto firmado; ausente si alguna posición no tiene valor en EUR (nunca un total parcial).")
    actualizado_en: str | None = None
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/portfolio"]


class PublicPortfolioResponse(_Envelope):
    data: PublicPortfolio

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "version": 1,
            "posiciones": [{
                "ticker": "MSFT", "nombre": "Microsoft", "cantidad": 10.0,
                "valor_eur": 4600.0, "peso_pct": 100.0, "tesis_id": "42",
            }],
            "valor_total_eur": 4600.0,
            "actualizado_en": "2026-12-15T08:00:00+00:00",
            "source": "GerarAI", "api_path": "/api/v1/portfolio",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Watchlist -------------------------------------------------------------


class PublicWatchlistItem(BaseModel):
    symbol: str
    company: str | None
    added_at: str | None = Field(description="Fecha y hora registradas en ISO 8601, si constan.")
    api_path: str


class PublicWatchlistPage(BaseModel):
    items: list[PublicWatchlistItem]
    total: int = Field(ge=0, description="Número de filas devueltas, no el total de la lista.")
    limit: int = Field(ge=1, le=500)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None = Field(description="Offset de la página siguiente; null si no queda otra.")
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/watchlist"]


class PublicWatchlistResponse(_Envelope):
    data: PublicWatchlistPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "items": [{
                "symbol": "MSFT", "company": "Microsoft",
                "added_at": "2026-12-01T10:00:00+00:00",
                "api_path": "/api/v1/companies/MSFT",
            }],
            "total": 1, "limit": 500, "offset": 0,
            "has_more": False, "next_offset": None,
            "source": "GerarAI", "api_path": "/api/v1/watchlist",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- ProPicks --------------------------------------------------------------


class PublicProPickRun(BaseModel):
    id: int
    as_of: str | None
    status: str
    funnel_version: str | None
    universe_size: int | None
    passed_count: int | None
    top_n: int | None
    shared: bool = Field(
        description="true si es la selección pública compartida porque tu cuenta aún no tiene run propio utilizable.")


class PublicProPick(BaseModel):
    rank: int | None
    ticker: str
    name: str | None
    sector: str | None
    currency: str | None
    score: float | None
    metrics: JsonValue
    coverage: JsonValue
    api_path: str
    thesis_api_path: str
    valuation_api_path: str


class PublicProPicksPage(BaseModel):
    run: PublicProPickRun | None = Field(
        description="null (con picks vacío) si aún no hay selección utilizable; no es un 404.")
    picks: list[PublicProPick]
    total: int = Field(ge=0)
    returned: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None
    shared: bool
    note: str
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/propicks"]


class PublicProPicksResponse(_Envelope):
    data: PublicProPicksPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "run": {
                "id": 12, "as_of": "2026-12-15T08:00:00+00:00",
                "status": "completed", "funnel_version": "v3",
                "universe_size": 800, "passed_count": 20, "top_n": 20,
                "shared": False,
            },
            "picks": [{
                "rank": 1, "ticker": "MSFT", "name": "Microsoft",
                "sector": "Technology", "currency": "USD", "score": 0.87,
                "metrics": {"roic": 0.28}, "coverage": {"fundamentals": True},
                "api_path": "/api/v1/companies/MSFT",
                "thesis_api_path": "/api/v1/companies/MSFT/thesis",
                "valuation_api_path": "/api/v1/companies/MSFT/valuation",
            }],
            "total": 20, "returned": 1, "limit": 20, "offset": 0,
            "has_more": True, "next_offset": 1, "shared": False,
            "note": "Investigación, no asesoramiento financiero.",
            "source": "GerarAI", "api_path": "/api/v1/propicks",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Screener --------------------------------------------------------------


class PublicScreen(BaseModel):
    id: int
    name: str
    description: str | None
    criteria: JsonValue
    ranking_formula: str | None
    ranking_direction: str | None
    active: bool
    last_run_at: str | None = Field(description="Fecha de la última ejecución; null si no consta.")
    matches_count: int = Field(ge=0)
    matches_api_path: str = Field(description="Ruta de la API v1 para consultar las coincidencias activas de este screener.")


class PublicScreensPage(BaseModel):
    screens: list[PublicScreen]
    total: int = Field(ge=0)
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/screener/screens"]


class PublicScreensResponse(_Envelope):
    data: PublicScreensPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "screens": [{
                "id": 5, "name": "Calidad barata", "description": None,
                "criteria": {"roic_min": 0.15}, "ranking_formula": "roic",
                "ranking_direction": "desc", "active": True,
                "last_run_at": "2026-12-15T08:00:00+00:00",
                "matches_count": 12,
                "matches_api_path": "/api/v1/screener/screens/5/matches",
            }],
            "total": 1, "source": "GerarAI",
            "api_path": "/api/v1/screener/screens",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


class PublicScreenSummary(BaseModel):
    id: int
    name: str
    active: bool
    criteria: JsonValue
    last_run_at: str | None = Field(description="Fecha de la última ejecución; null si no consta.")


class PublicScreenMatch(BaseModel):
    ticker: str
    name: str | None
    result: JsonValue = Field(description="Resultado guardado en la ejecución del screener, no una medición en directo.")
    first_matched_at: str | None
    last_matched_at: str | None
    api_path: str


class PublicScreenMatchesPage(BaseModel):
    screen: PublicScreenSummary
    matches: list[PublicScreenMatch] = Field(description="Coincidencias activas en esta página, por ticker; [] si no hay filas.")
    total: int = Field(ge=0, description="Coincidencias activas totales.")
    returned: int = Field(ge=0, description="Número de filas de esta página, no el total.")
    limit: int = Field(ge=1, le=500)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None = Field(description="Offset siguiente solo si has_more es verdadero. null si no queda otra página.")
    source: Literal["GerarAI"]
    api_path: str


class PublicScreenMatchesResponse(_Envelope):
    data: PublicScreenMatchesPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "screen": {
                "id": 5, "name": "Calidad barata", "active": True,
                "criteria": {"roic_min": 0.15},
                "last_run_at": "2026-12-15T08:00:00+00:00",
            },
            "matches": [{
                "ticker": "MSFT", "name": "Microsoft",
                "result": {"roic": 0.28},
                "first_matched_at": "2026-12-10T08:00:00+00:00",
                "last_matched_at": "2026-12-15T08:00:00+00:00",
                "api_path": "/api/v1/companies/MSFT",
            }],
            "total": 12, "returned": 1, "limit": 1, "offset": 0,
            "has_more": True, "next_offset": 1, "source": "GerarAI",
            "api_path": "/api/v1/screener/screens/5/matches",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- Community -------------------------------------------------------------


class PublicCommunityThesis(BaseModel):
    id: int
    title: str
    ticker: str | None
    summary: str | None
    author: str | None
    visibility: str = Field(description="public, paid o private (solo las tuyas).")
    price_cents: int | None
    currency: str | None
    paywall_status: str | None
    version: int
    mine: bool
    can_read_full: bool
    adopted: bool
    adopted_version: int | None
    update_available: bool
    corrections_count: int = Field(ge=0)
    like_count: int = Field(ge=0)
    my_like: bool
    comment_count: int = Field(ge=0)
    fork_count: int = Field(ge=0)
    forked_from_publication_id: int | None
    forked_from_author: str | None
    updated_at: str | None


_COMMUNITY_EXAMPLE = {
    "id": 31, "title": "Microsoft: la nube como foso", "ticker": "MSFT",
    "summary": "Tesis pública de ejemplo.", "author": "inversora",
    "visibility": "public", "price_cents": None, "currency": "EUR",
    "paywall_status": None, "version": 2, "mine": False,
    "can_read_full": True, "adopted": False, "adopted_version": None,
    "update_available": False, "corrections_count": 0, "like_count": 4,
    "my_like": False, "comment_count": 1, "fork_count": 0,
    "forked_from_publication_id": None, "forked_from_author": None,
    "updated_at": "2026-12-15T08:00:00+00:00",
}


class PublicCommunityFeedPage(BaseModel):
    items: list[PublicCommunityThesis]
    paywall_status: str
    total: int = Field(ge=0)
    returned: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/community/theses"]


class PublicCommunityFeedResponse(_Envelope):
    data: PublicCommunityFeedPage

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            "items": [_COMMUNITY_EXAMPLE], "paywall_status": "prepared",
            "total": 1, "returned": 1, "limit": 50, "offset": 0,
            "has_more": False, "next_offset": None, "source": "GerarAI",
            "api_path": "/api/v1/community/theses",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


class PublicCommunityCorrection(BaseModel):
    id: int
    kind: str
    claim_excerpt: str | None
    correction: str | None
    citation: str | None
    status: str
    created_at: str | None


class PublicCommunityThesisDetail(PublicCommunityThesis):
    corrections: list[PublicCommunityCorrection]
    chunk_count: int = Field(ge=0)
    content: str | None = Field(
        description="Texto acotado a 20.000 caracteres solo con include_content=true y derecho a leerla entera; si no, null.")
    content_truncated: bool
    source: Literal["GerarAI"]
    api_path: str


class PublicCommunityThesisResponse(_Envelope):
    data: PublicCommunityThesisDetail

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": {
            **_COMMUNITY_EXAMPLE, "corrections": [], "chunk_count": 8,
            "content": None, "content_truncated": False,
            "source": "GerarAI", "api_path": "/api/v1/community/theses/31",
        },
        "meta": {"request_id": "0123456789abcdef"},
    }})


# --- OpenAPI discovery -----------------------------------------------------


_OPENAPI_EXAMPLE = {"openapi": "3.1.0", "info": {"title": "GerarAI API pública", "version": "1.0.0"}, "paths": {}}


class PublicOpenApiInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str
    version: str


class PublicOpenApiDocument(BaseModel):
    """Documento OpenAPI sin envoltorio, importable con format=raw."""

    model_config = ConfigDict(extra="allow", json_schema_extra={"example": _OPENAPI_EXAMPLE})

    openapi: Literal["3.1.0"]
    info: PublicOpenApiInfo
    paths: dict[str, Any]


class PublicOpenApiResponse(_Envelope):
    """Sin format=raw el documento viaja en el envoltorio {data, meta}."""

    data: PublicOpenApiDocument

    model_config = ConfigDict(json_schema_extra={"example": {
        "data": _OPENAPI_EXAMPLE,
        "meta": {"request_id": "0123456789abcdef"},
    }})


#: Every typed 200 envelope, for openapi_document() to publish.
PUBLIC_V1_RESPONSES: tuple[type[BaseModel], ...] = (
    PublicOpenApiResponse,
    PublicMeResponse,
    PublicCompaniesResponse,
    PublicCompanyResponse,
    PublicValuationResponse,
    PublicThesisResponse,
    PublicPortfolioResponse,
    PublicProPicksResponse,
    PublicWatchlistResponse,
    PublicScreensResponse,
    PublicScreenMatchesResponse,
    PublicCommunityFeedResponse,
    PublicCommunityThesisResponse,
)
