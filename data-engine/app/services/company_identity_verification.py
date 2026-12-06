"""Verificación de identidad de un ticker fuera del maestro por doble coincidencia.

Política: un ticker desconocido solo abre ficha cuando DOS fuentes
independientes coinciden en la identidad del emisor y no hay homónimo
conocido con otra identidad en el maestro:

1. SEC EDGAR (`company_tickers.json`): el ticker existe y su razón social es
   compatible con el nombre que da el proveedor de mercado.
2. Proveedor de mercado (Finnhub `/stock/profile2`): el símbolo existe, tiene
   nombre propio y cotiza en una bolsa de EE. UU. (la SEC solo cubre emisores
   que presentan ante ella, incluidos los foreign private issuers 20-F/6-K
   como BWMX en Nasdaq).

Sin doble coincidencia NO se crea identidad: se devuelve el veredicto con la
evidencia de cada fuente y el motivo, y la ficha sigue bloqueada con un
estado honesto. Nunca se adoptan datos de una sola fuente como identidad.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Marcadores de bolsas de EE. UU. tal como los devuelve Finnhub profile2
# (campo `exchange`, p. ej. "NASDAQ NMS - GLOBAL MARKET", "NEW YORK STOCK EXCHANGE").
_US_EXCHANGE_MARKERS = ("NASDAQ", "NYSE", "NEW YORK STOCK", "NYSE AMERICAN", "NYSE ARCA", "BATS", "CBOE", "IEX")

# Coletillas societarias sin valor distintivo, en varios idiomas.
# Coletillas societarias que NO aportan su inicial a una sigla. A
# diferencia de ``_LEGAL_SUFFIXES`` (que también descarta «group» o
# «international» como tokens distintivos), aquí «Group» e «International»
# SÍ son contenido: son la G y la I de IAG.
_ACRONYM_SUFFIXES = {
    "inc", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "llp",
    "plc", "sa", "saa", "sab", "sapi", "cv", "se", "nv", "ag", "spa", "srl",
    "bv", "gmbh", "sas", "sarl", "sl", "ab", "asa", "oyj", "pcl", "ltda",
}


_LEGAL_SUFFIXES = {
    "inc", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "plc",
    "sa", "saa", "sab", "sapi", "cv", "se", "nv", "ag", "spa", "srl", "bv",
    "de", "the", "group", "holdings", "holding", "international", "intl",
    # «class» es marcador de clase de acción (Alphabet Inc Class A), no de emisor.
    "class",
}

# Descriptores genéricos de sector (no societarios): tampoco prueban
# identidad por sí solos. «Real estate» hizo compatible a LAR ESPAÑA REAL
# ESTATE SOCIMI con LEAD REAL ESTATE CO LTD (homónimo real de prod, medido
# por el piloto en la simulación #6415, 6-dic-2026): el solape {real,
# estate} bastaba para la regla del 2/3. «Group»/«holdings» ya viven en
# ``_LEGAL_SUFFIXES``. Consecuencia fail closed: un nombre formado SOLO por
# tokens genéricos no prueba identidad aunque sea idéntico en ambos lados.
_GENERIC_DESCRIPTORS = {
    "real", "estate",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _norm_text(value: str) -> str:
    """Minúsculas sin acentos ni puntuación, para comparar razones sociales."""
    ascii_form = (
        unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    )
    return " ".join(_TOKEN_RE.findall(ascii_form.lower()))


def _distinctive_tokens(name: str) -> set[str]:
    return {
        t
        for t in _norm_text(name).split()
        if t not in _LEGAL_SUFFIXES and t not in _GENERIC_DESCRIPTORS and len(t) > 1
    }


def _generic_tokens(name: str) -> set[str]:
    return {t for t in _norm_text(name).split() if t in _GENERIC_DESCRIPTORS}


def names_compatible(sec_name: str, provider_name: str) -> bool:
    """Compatibilidad conservadora de razón social entre SEC y proveedor.

    Exige que TODOS los tokens distintivos del nombre más corto estén en el
    otro (Betterware de Mexico ⊆ Betterware de Mexico SAPI de CV) o que el
    solape cubra al menos dos tercios de ambos lados con 2+ tokens. Los
    tokens genéricos de sector (``_GENERIC_DESCRIPTORS``: «real estate») no
    son distintivos y no prueban identidad ni solos ni acompañados. Cualquier
    otra cosa se trata como NO coincidente (fail closed).
    """
    a, b = _distinctive_tokens(sec_name), _distinctive_tokens(provider_name)
    if not a or not b:
        return False
    overlap = a & b
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    # Riesgo conocido aceptado (#6415, dry-run con nombres de prod): un nombre
    # de un token subconjunto del de un homónimo («Santander» vs «Santander
    # Consumer USA Holdings») pasa la guarda. Rechazarlo aquí rompió fichas
    # legítimas de un token (Berkshire, Amazon, Meta, Toyota, Philips...) en
    # TODOS los consumidores (regresión medida por el auditor en v2), y
    # endurecerlo solo en sec_identity_mismatch rompería refrescos 20-F
    # legítimos («Toyota» es subconjunto de «Toyota Motor Corp»).
    # Quitar genericos NO puede hacer mas permisivo el subconjunto («Alpha
    # Real Estate» vs «Alpha Mining Corp»: falso aceptado, peor que un falso
    # rechazo): ambos lados deben llevar el MISMO conjunto de genericos.
    if shorter and shorter <= longer:
        return _generic_tokens(sec_name) == _generic_tokens(provider_name)
    return bool(overlap) and len(overlap) >= 2 and len(overlap) >= (2 * min(len(a), len(b)) + 2) // 3


def name_carries_identity(name: str | None, ticker: str | None) -> bool:
    """El nombre de la ficha aporta evidencia DISTINTA del ticker.

    Con name == ticker (altas masivas sin nombre: 50 de las 208 fichas
    UNKNOWN de prod, 3-dic-2026) la comparación de nombres no puede probar
    que un dato es de OTRO emisor, y rechazar legítimos es peor que no
    contrastar: sin identidad en el nombre no hay contraste que hacer.
    Misma política que ``card_name_carries_identity`` (refresh financiero).
    """
    text = (name or "").strip().upper()
    return bool(text) and text != (ticker or "").strip().upper()


def _acronym_of(short: str, long_name: str) -> bool:
    """``short`` es la sigla EXACTA del nombre largo: sus letras son las
    iniciales de TODOS los tokens con contenido del largo (las coletillas
    societarias no aportan; «International»/«Group» sí: son la I y la G de
    IAG).

    «BBVA» lo es de «Banco Bilbao Vizcaya Argentaria, S.A.». Reglas
    anti-falso-aceptado (un falso aceptado es peor que un falso rechazo):

    - mínimo 3 letras («IT» no puede ser sigla de «Illinois Tool Works»:
      sobra la W);
    - la sigla no puede ser un token del nombre («ai» es un token de
      «C3.ai», no su sigla: una ficha «AI»/«AI» NO es C3.ai);
    - sin saltos: si sobra o falta una inicial de contenido, no es sigla.
    """
    letters = _norm_text(short).replace(" ", "")
    if len(letters) < 3 or not letters.isalpha():
        return False
    tokens = _norm_text(long_name).split()
    if letters in tokens:
        return False
    initials = "".join(
        t[0] for t in tokens if len(t) > 1 and t not in _ACRONYM_SUFFIXES
    )
    return letters == initials


def sec_name_related_to_card(sec_name: str, card_name: str | None) -> bool:
    """La razón social de la SEC puede ser el emisor de la ficha aunque el
    nombre de la ficha esté acortado: compatible por tokens
    (``names_compatible``) o sigla de los tokens del otro lado
    («BBVA»/«IAG»). Cualquier otra cosa («PRIM» vs «Perimeter Solutions») es
    una razón social COMPLETAMENTE DISTINTA: no hay atajo que valga.
    """
    card = (card_name or "").strip()
    if not (sec_name or "").strip() or not card:
        return False
    # Un nombre de UNA palabra corta que es un token de la otra razón social
    # no prueba identidad: «AI» es una palabra de «C3.ai, Inc.», no su sigla,
    # y «IT» no es «Illinois Tool Works». Solo se rechaza cuando el otro lado
    # aporta más contenido («IBM»/«IBM Corp» sigue valiendo).
    if _short_token_inside(card, sec_name) or _short_token_inside(sec_name, card):
        return False
    if names_compatible(sec_name, card):
        return True
    return _acronym_of(card, sec_name) or _acronym_of(sec_name, card)


def _short_token_inside(short: str, long_name: str) -> bool:
    """``short`` es una sola palabra de <=4 letras que aparece como token de
    contenido NO PRINCIPAL de ``long_name``, que aporta más contenido.

    El primer token de contenido es el nombre propio del emisor y sí prueba
    identidad («Meta» ES «Meta Platforms, Inc.», «Ford» ES «Ford Motor Co»);
    el ambiguo es el token corto NO inicial («ai» en «C3.ai»: la ficha «AI»
    de Airtificial no es C3.ai). Borde medido por el auditor: 5+ letras ya
    no se considera sigla ambigua y pasa por ``names_compatible``.
    """
    token = _norm_text(short)
    if not token or " " in token or len(token) > 4:
        return False
    content = [
        t for t in _norm_text(long_name).split()
        if len(t) > 1 and t not in _LEGAL_SUFFIXES
    ]
    return token in content[1:] and len(content) > 1


def is_us_exchange(exchange: str | None) -> bool:
    value = (exchange or "").upper()
    return any(marker in value for marker in _US_EXCHANGE_MARKERS)


@dataclass(frozen=True)
class IdentityVerdict:
    ticker: str
    verified: bool
    reasons: list[str] = field(default_factory=list)
    sec: dict | None = None
    provider: dict | None = None


def compare_identities(
    ticker: str,
    sec_entry: dict | None,
    provider_profile: dict | None,
) -> IdentityVerdict:
    """Veredicto de doble coincidencia. Puro y determinista: testeable sin red.

    ``sec_entry``: fila de company_tickers.json (cik_str, ticker, title).
    ``provider_profile``: respuesta de Finnhub /stock/profile2.
    """
    wanted = ticker.strip().upper()
    reasons: list[str] = []
    sec_evidence = None
    provider_evidence = None

    if sec_entry is not None:
        sec_evidence = {
            "cik": str(sec_entry.get("cik_str", "")),
            "ticker": str(sec_entry.get("ticker", "")).upper(),
            "name": str(sec_entry.get("title", "")),
        }
    if provider_profile is not None:
        provider_evidence = {
            "ticker": str(provider_profile.get("ticker", "")).upper(),
            "name": str(provider_profile.get("name", "") or ""),
            "exchange": str(provider_profile.get("exchange", "") or ""),
            "country": str(provider_profile.get("country", "") or ""),
            "currency": str(provider_profile.get("currency", "") or ""),
        }

    if sec_evidence is None:
        reasons.append("sec_sin_registro: el ticker no presenta ante la SEC")
    if provider_evidence is None or not provider_evidence["name"].strip():
        reasons.append("proveedor_sin_perfil: el proveedor no conoce el símbolo")
        provider_evidence = provider_evidence or None
    if sec_evidence is None or provider_evidence is None:
        return IdentityVerdict(ticker=wanted, verified=False, reasons=reasons,
                               sec=sec_evidence, provider=provider_evidence)

    if sec_evidence["ticker"] != wanted or provider_evidence["ticker"] != wanted:
        reasons.append("ticker_no_coincide: SEC/proveedor no usan el símbolo exacto")
    if not provider_evidence["currency"].strip():
        # La moneda nunca se asume (nada de USD por defecto): sin evidencia del
        # proveedor la ficha no se crea y la UI la muestra como N/D.
        reasons.append("moneda_desconocida: el proveedor no declara la divisa del listado")
    if not is_us_exchange(provider_evidence["exchange"]):
        reasons.append(
            f"mercado_no_sec: la bolsa del proveedor ({provider_evidence['exchange'] or 'desconocida'}) "
            "no es de EE. UU.; la SEC no puede contrastar esa identidad"
        )
    if not names_compatible(sec_evidence["name"], provider_evidence["name"]):
        reasons.append(
            f"nombre_no_coincide: SEC «{sec_evidence['name']}» vs proveedor «{provider_evidence['name']}»"
        )

    return IdentityVerdict(
        ticker=wanted,
        verified=not reasons,
        reasons=reasons,
        sec=sec_evidence,
        provider=provider_evidence,
    )


# Bolsas de EE. UU. donde el ticker de la SEC identifica al emisor. Más amplio
# que _US_EXCHANGE_MARKERS (que decide si se ABRE una ficha nueva): aquí solo
# se decide si hace falta contrastar la razón social, y un OTC/AMEX de EE. UU.
# sigue siendo un ticker de la SEC.
_SEC_TICKER_EXCHANGE_MARKERS = (*_US_EXCHANGE_MARKERS, "OTC", "AMEX", "NYSE MKT")


def is_foreign_listing(exchange: str | None) -> bool:
    """La ficha cotiza en una bolsa CONOCIDA que no es de EE. UU.

    Sin bolsa declarada no se presume nada (False): el comportamiento previo
    sigue intacto para fichas sin ese dato.
    """
    listing = (exchange or "").strip().upper()
    if not listing:
        return False
    return not any(marker in listing for marker in _SEC_TICKER_EXCHANGE_MARKERS)


def sec_identity_mismatch(
    *,
    company_name: str | None,
    exchange: str | None,
    sec_entity_name: str | None,
) -> str | None:
    """Motivo por el que una entidad de la SEC NO es el emisor de la ficha, o None.

    El ticker de EDGAR es un símbolo de EE. UU.: fuera de su bolsa un mismo
    ticker es OTRO emisor (PRIM en BME vs Perimeter Solutions en NYSE, ambos
    «PRM»). Con listado no estadounidense la razón social de la SEC tiene que
    casar con la de la ficha (``names_compatible``); un foreign private issuer
    que sí presenta ante la SEC (20-F) casa por nombre. En una bolsa de EE. UU.,
    o sin bolsa o sin razón social que contrastar, no hay nada que objetar y
    el comportamiento no cambia.
    """
    sec_name = (sec_entity_name or "").strip()
    if not sec_name or not is_foreign_listing(exchange):
        return None
    # Una ficha con nombre de UNA palabra corta que es un token de la razón
    # social SEC no prueba identidad aunque ``names_compatible`` la acepte
    # por subconjunto: «AI» es una palabra de «C3.ai, Inc.», no su emisor
    # (contaminación real de prod, 3-dic-2026). Un falso aceptado es peor
    # que un falso rechazo.
    if _short_token_inside(company_name or "", sec_name):
        return (
            f"el nombre de la ficha «{company_name or ''}» es solo una palabra de "
            f"la entidad de la SEC «{sec_name}» (cotiza en {exchange}): no prueba identidad"
        )
    if names_compatible(sec_name, company_name or ""):
        return None
    return (
        f"la entidad de la SEC «{sec_name}» no es el emisor de la ficha "
        f"«{company_name or ''}» (cotiza en {exchange}): mismo ticker, otro emisor"
    )
