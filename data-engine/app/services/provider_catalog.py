"""Catalogo CERRADO de fuentes de datos que admiten clave de usuario (BYOK).

A diferencia del BYOK de LLM, aqui NO hay URL libre: la base_url oficial es
parte de la ficha y nunca la elige el usuario (SSRF: no hay validate_base_url
porque no hay base_url que validar). Cada fila declara como autentica la
fuente (query param o cabecera) y su nota de licencia cuando el plan gratis
limita el uso. El conector sigue usando la clave global de la plataforma hasta
que su fase de migracion lo cablee; esta tabla solo guarda las claves.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DataProviderSpec:
    """Ficha de una fuente de datos con clave."""

    provider_id: str
    name: str
    base_url: str
    #: Donde viaja la clave: nombre del query param ("apikey") o de la
    #: cabecera ("X-Api-Key"). Declarativo: lo usa el conector en su fase.
    auth_param: str
    auth_location: str  # "query" | "header"
    #: Aviso de licencia que la UI muestra ANTES de guardar la clave.
    #: None = sin restriccion conocida mas alla de los ToS estandar.
    license_note: str | None = None
    #: La fuente autentica con par clave+secreto (Alpaca: APCA-API-KEY-ID
    #: + APCA-API-SECRET-KEY). El secreto se guarda cifrado en su propia
    #: columna (migracion 0198), nunca junto a la clave ni en claro.
    requires_secret: bool = False
    categories: tuple[str, ...] = ()
    probe_path: str = ""
    probe_params: tuple[tuple[str, str], ...] = ()


#: Fuentes con clave que admiten BYOK, en el orden de migracion acordado.
#: FMP y Finnhub: el plan gratis es SOLO uso personal; la clave del usuario
#: es suya y sus datos se namespaccean por tenant+hash(clave), nunca se
#: sirven a otros tenants ni se paga con la clave global.
DATA_PROVIDER_CATALOG: dict[str, DataProviderSpec] = {
    "fred": DataProviderSpec(
        "fred",
        "FRED (Reserva Federal de St. Louis)",
        "https://api.stlouisfed.org/fred",
        "api_key",
        "query",
    ),
    "eia": DataProviderSpec(
        "eia",
        "EIA (Departamento de Energia de EE.UU.)",
        "https://api.eia.gov/v2",
        "api_key",
        "query",
    ),
    "companies_house": DataProviderSpec(
        "companies_house",
        "Companies House (Reino Unido)",
        "https://api.company-information.service.gov.uk",
        "Authorization",
        "header",
    ),
    "openfigi": DataProviderSpec(
        "openfigi",
        "OpenFIGI (Bloomberg)",
        "https://api.openfigi.com/v3",
        "X-OPENFIGI-APIKEY",
        "header",
    ),
    "fmp": DataProviderSpec(
        "fmp",
        "Financial Modeling Prep",
        "https://financialmodelingprep.com/stable",
        "apikey",
        "query",
        license_note=(
            "El plan gratis de FMP es solo para uso personal: los datos que"
            " traiga tu clave se usan solo en tu espacio y nunca se sirven a"
            " otros usuarios."
        ),
    ),
    "finnhub": DataProviderSpec(
        "finnhub",
        "Finnhub",
        "https://finnhub.io/api/v1",
        "token",
        "query",
        license_note=(
            "El plan gratis de Finnhub es solo para uso personal: los datos"
            " que traiga tu clave se usan solo en tu espacio y nunca se sirven"
            " a otros usuarios."
        ),
    ),
    "tiingo": DataProviderSpec(
        "tiingo",
        "Tiingo (precios EOD ajustados)",
        "https://api.tiingo.com",
        "token",
        "query",
        license_note=(
            "El plan Starter gratis de Tiingo es solo para uso personal o"
            " interno: los datos que traiga tu clave se usan solo en tu"
            " espacio y nunca se sirven a otros usuarios."
        ),
    ),
    "twelvedata": DataProviderSpec(
        "twelvedata",
        "Twelve Data (precios, forex y metales intradia)",
        "https://api.twelvedata.com",
        "Authorization",  # "Authorization: apikey <clave>" (twelvedata.com/auth.md): fuera de la URL
        "header",
        license_note=(
            "El plan Basic gratis de Twelve Data es solo para uso personal o"
            " interno (8 creditos/min, 800/dia; cada precio de ficha gasta 1"
            " credito): los datos se usan solo en tu espacio, no se sirven a"
            " otros usuarios y hay que borrarlos tras cancelar la cuenta."
        ),
    ),
    "alpaca": DataProviderSpec(
        "alpaca",
        "Alpaca (precios EE. UU. IEX/SIP)",
        "https://data.alpaca.markets",
        "APCA-API-KEY-ID",  # + APCA-API-SECRET-KEY: par clave+secreto
        "header",
        license_note=(
            "Alpaca gratis da tiempo real solo del mercado IEX (una bolsa);"
            " el consolidado SIP exige plan de pago de Alpaca. Los precios"
            " que traiga tu clave se usan solo en tu sesion, sin cache"
            " compartida ni redistribucion a otros usuarios."
        ),
        requires_secret=True,
    ),
    "alpha_vantage": DataProviderSpec(
        "alpha_vantage",
        "Alpha Vantage",
        "https://www.alphavantage.co",
        "apikey",
        "query",
    ),
    "massive": DataProviderSpec(
        "massive", "Massive (antes Polygon.io)", "https://api.massive.com",
        "Authorization", "header",
        license_note="Los planes individuales de Massive son de uso personal: los datos de tu clave solo se usan en tu espacio y nunca se sirven a otros usuarios.",
    ),
    "eodhd": DataProviderSpec(
        "eodhd", "EODHD (bolsas globales)", "https://eodhd.com",
        # EODHD autentica con ?api_token=<clave> (eodhd.com/api/user);
        # un Bearer devuelve 401 aunque la clave sea valida.
        "api_token", "query",
        license_note="Los planes personales de EODHD son de uso personal: los datos de tu clave solo se usan en tu espacio y nunca se sirven a otros usuarios.",
    ),
    "marketaux": DataProviderSpec(
        "marketaux", "Marketaux (noticias por ticker)", "https://api.marketaux.com/v1",
        "api_token", "query",
        license_note="Los datos traidos con tu clave de Marketaux solo se usan en tu espacio y nunca se sirven a otros usuarios.",
    ),
    "intrinio": DataProviderSpec(
        "intrinio", "Intrinio (fundamentales EE. UU.)", "https://api-v2.intrinio.com",
        "Authorization", "header",
        license_note="El plan individual de Intrinio es personal, sin display ni redistribucion: los datos de tu clave solo se usan en tu espacio.",
    ),
}

# Metadatos de descubrimiento/sonda: categorias buscables y llamada minima.
# La sonda nunca escribe cache ni datos: solo valida la clave guardada.
_PROVIDER_META: dict[str, tuple[tuple[str, ...], str, tuple[tuple[str, str], ...]]] = {
    "fred": (("macro", "tipos"), "/series", (("series_id", "DGS10"), ("file_type", "json"))),
    "eia": (("energia", "macro"), "/petroleum/pri/spt/data/", (("frequency", "weekly"), ("data[0]", "value"), ("length", "1"))),
    "companies_house": (("empresas", "filings"), "/search/companies", (("q", "Tesco"), ("items_per_page", "1"))),
    "openfigi": (("identificadores",), "/mapping", ()),
    "fmp": (("precios", "fundamentales", "noticias"), "/quote", (("symbol", "AAPL"),)),
    "finnhub": (("precios", "fundamentales", "noticias"), "/quote", (("symbol", "AAPL"),)),
    "tiingo": (("precios", "noticias"), "/tiingo/daily/AAPL", ()),
    "twelvedata": (("precios", "fundamentales", "forex"), "/price", (("symbol", "AAPL"),)),
    "alpaca": (("precios",), "/v2/stocks/AAPL/snapshot", (("feed", "iex"),)),
    "alpha_vantage": (("precios", "fundamentales", "noticias", "macro"), "/query", (("function", "GLOBAL_QUOTE"), ("symbol", "IBM"))),
    "massive": (("precios", "noticias", "opciones"), "/v2/aggs/ticker/AAPL/prev", ()),
    "eodhd": (("precios", "fundamentales", "noticias"), "/api/user", (("fmt", "json"),)),
    "marketaux": (("noticias",), "/news/all", (("symbols", "AAPL"), ("limit", "1"))),
    "intrinio": (("precios", "fundamentales"), "/companies/AAPL", ()),
}
for _pid, (_cats, _path, _params) in _PROVIDER_META.items():
    if _pid in DATA_PROVIDER_CATALOG:
        _spec = DATA_PROVIDER_CATALOG[_pid]
        object.__setattr__(_spec, "categories", _cats)
        object.__setattr__(_spec, "probe_path", _path)
        object.__setattr__(_spec, "probe_params", _params)


def get_provider_spec(provider_id: str) -> DataProviderSpec | None:
    """Ficha del catalogo o None si el id no existe (catalogo cerrado)."""
    return DATA_PROVIDER_CATALOG.get(provider_id)
