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
        "Twelve Data (forex y metales intradia)",
        "https://api.twelvedata.com",
        "Authorization",  # "Authorization: apikey <clave>" (twelvedata.com/auth.md): fuera de la URL
        "header",
        license_note=(
            "El plan Basic gratis de Twelve Data es solo para uso personal o"
            " interno (8 creditos/min, 800/dia): los datos se usan solo en tu"
            " espacio, no se sirven a otros usuarios y hay que borrarlos tras"
            " cancelar la cuenta."
        ),
    ),
    "alpha_vantage": DataProviderSpec(
        "alpha_vantage",
        "Alpha Vantage",
        "https://www.alphavantage.co",
        "apikey",
        "query",
    ),
}


def get_provider_spec(provider_id: str) -> DataProviderSpec | None:
    """Ficha del catalogo o None si el id no existe (catalogo cerrado)."""
    return DATA_PROVIDER_CATALOG.get(provider_id)
