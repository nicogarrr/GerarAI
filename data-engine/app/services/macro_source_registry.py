"""Registro único de fuentes macro oficiales que el Cerebro lee en vivo.

El Cerebro (y el pack de evidencia macro) solo conocen el CONTRATO de este
registro, nunca la fuente concreta: cada entrada declara cómo se pide la
fuente y bajo qué palabras la pregunta la invoca. Una fuente nueva (COT,
BEA, Census, SimFin, Treasury, SOFR, NFCI, World Bank, OCDE...) entra como
una fila más en ``MACRO_SOURCES`` cuando su servicio cumple el contrato;
no se cablea nada por fuente en el cerebro.

Cada fila declara dos ámbitos:

- ``cerebro``: el tool del chat la consulta EN VIVO y cita fuente+periodo.
- ``evidencia``: el pack macro de la tesis v2 y del régimen la incluye.
  Ese flujo es zona de Nico: una fuente nueva entra SOLO en ``cerebro`` y
  el pack de evidencia queda EXACTAMENTE como estaba (BCE + Eurostat)
  hasta que él decida ampliarlo. ``EVIDENCE_SOURCES`` fija ese conjunto
  y hay un test que lo pinea.

Contrato de cada servicio (fijado por eurostat_macro_service y
ecb_macro_service)::

    {"status": "ok" | "partial" | "unavailable",
     "indicators": [{"id", "nombre", "unidad", "fuente", "fuente_url",
                     "valor", "periodo", "estado", "aviso", ...}]}

``estado`` por indicador: ``ok``, ``desfasado``, ``sin_datos`` o
``no_disponible``; el ``aviso`` literal de la fuente SIEMPRE se propaga.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

#: Estados que permiten mostrar la cifra; el resto se declara sin cifra.
ESTADOS_CON_CIFRA = ("ok", "desfasado")


@dataclass(frozen=True)
class MacroSourceSpec:
    """Una fuente macro oficial registrada."""

    id: str
    nombre: str
    # Ruta "modulo:funcion" del fetcher async que cumple el contrato.
    fetcher: str
    # Palabras (regex, ES+EN) que enrutan la pregunta a esta fuente.
    keywords: tuple[str, ...]
    # Regex propia compilada (derivada de keywords; no se pasa a mano).
    pattern: re.Pattern = field(init=False)
    #: Ámbitos de la fuente: "cerebro" (tool del chat en vivo) y/o
    #: "evidencia" (pack macro de tesis/régimen, zona de tesis v2 de Nico).
    #: Las dos fuentes originales (BCE, Eurostat) están en ambos; una fila
    #: nueva entra solo en "cerebro".
    ambitos: tuple[str, ...] = ("cerebro", "evidencia")
    #: False = no entra en el panorama general («dame el contexto macro»):
    #: bloque multi-país largo o dato estructural anual (Census, World Bank)
    #: o posicionamiento semanal (COT), que inundarían la respuesta. Sigue
    #: respondiendo a su pregunta directa con fuente y periodo.
    panorama: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "pattern", re.compile(r"(?i)\b(?:" + "|".join(self.keywords) + r")"))


MACRO_SOURCES: tuple[MacroSourceSpec, ...] = (
    MacroSourceSpec(
        id="ecb",
        nombre="BCE",
        fetcher="app.services.ecb_macro_service:get_ecb_indicators",
        keywords=(
            r"bce",
            r"banco\s+central\s+europeo",
            r"ecb",
            r"eur[ií]bor",
            r"tipos?\s+de\s+inter[eé]s\s+(?:del\s+)?(?:bce|banco\s+central|euro)",
            r"tipo\s+(?:del\s+)?bce",
            r"bono\s+aaa",
            r"interest\s+rates?\s+(?:of\s+the\s+)?(?:ecb|euro)",
        ),
    ),
    MacroSourceSpec(
        id="eurostat",
        nombre="Eurostat",
        fetcher="app.services.eurostat_macro_service:get_eurostat_indicators",
        keywords=(
            r"eurostat",
            r"[aá]rea\s+euro",
            r"eurozona",
            r"zona\s+euro",
            r"euro\s+area",
            r"eurozone",
            r"paro\s+(?:del\s+|de\s+la\s+)?(?:[aá]rea|zona|euro)",
            r"pib\s+(?:del\s+|de\s+la\s+)?(?:[aá]rea|zona|euro)",
            r"unemployment\s+(?:in\s+the\s+)?euro",
            r"(?:gdp|pib)\s+euro(?:peo|zone|area|\s+area)",
            # España (geo=ES en el fetcher desde #8327): paro y PIB de
            # España también enrutan a Eurostat, junto a INE/OCDE.
            r"(?:paro|pib)\s+(?:de\s+|en\s+)?espa[nñ]a",
            r"eurostat[^.]{0,40}(?:espa[nñ]a|spain)",
            r"(?:paro|pib|ipc|inflaci[oó]n)\s+(?:de\s+espa[nñ]a\s+)?(?:seg[uú]n\s+|de\s+)?eurostat",
        ),
    ),
    MacroSourceSpec(
        id="bde",
        nombre="Banco de España",
        fetcher="app.services.bde_macro_service:get_bde_indicators",
        ambitos=("cerebro",),
        panorama=False,  # tras flag apagado: solo pregunta directa, no panorama
        keywords=(
            r"banco\s+de\s+espa[nñ]a",
            r"deuda\s+(?:p[úu]blica\s+)?(?:de\s+espa[nñ]a|pde|seg[úu]n\s+el\s+pde)",
            r"bono\s+espa[nñ]ol\s+a\s+10",
            r"bank\s+of\s+spain",
            r"spain(?:'s)?\s+(?:public\s+)?debt",
        ),
    ),
    MacroSourceSpec(
        id="ine",
        nombre="INE",
        fetcher="app.services.ine_macro_service:get_ine_indicators",
        ambitos=("cerebro",),
        panorama=False,  # tras flag apagado: solo pregunta directa, no panorama
        keywords=(
            r"ine\b",
            r"(?:ipc|inflaci[oó]n)\s+(?:de\s+|en\s+)?(?:espa[nñ]a|espa[nñ]ol)",
            r"paro\s+(?:de\s+|en\s+)?espa[nñ]a",
            r"tasa\s+de\s+paro\s+(?:de\s+|en\s+)?espa[nñ]a",
            r"\bepa\b",
            r"pib\s+(?:de\s+|en\s+)?espa[nñ]a",
            r"producto\s+interior\s+bruto\s+(?:de\s+)?espa[nñ]a",
            r"spain(?:'s)?\s+(?:cpi|inflation|unemployment|gdp)",
            r"(?:cpi|inflation|unemployment|gdp)\s+(?:in\s+|of\s+)?spain",
        ),
    ),
    # --- Fuentes oficiales USA/mundiales (ámbito "cerebro": chat en vivo) ---
    # Cada servicio ya existía para /macro-calendar y cumple el contrato del
    # registro; aquí solo se DECLARA la fila. Ninguna entra en "evidencia"
    # (tesis v2, zona de Nico): el pack macro de la tesis no cambia.
    MacroSourceSpec(
        id="treasury",
        nombre="US Department of the Treasury",
        fetcher="app.services.treasury_macro_service:get_treasury_indicators",
        ambitos=("cerebro",),
        keywords=(
            r"bonos?\s+del\s+tesoro",
            r"letras?\s+del\s+tesoro",
            r"tipos?\s+del\s+tesoro",
            r"curva\s+de\s+(?:tipos|rendimientos)",
            r"treasury",
            r"yield\s+curve",
        ),
    ),
    MacroSourceSpec(
        id="fed_h41",
        nombre="Board of Governors (H.4.1)",
        fetcher="app.services.fed_liquidity_service:get_fed_liquidity",
        ambitos=("cerebro",),
        panorama=False,
        keywords=(
            r"liquidez\s+neta\s+(?:de\s+la\s+fed|de\s+la\s+reserva\s+federal|fed)",
            r"(?:fed|federal\s+reserve)\s+net\s+liquidity",
            r"balance\s+de\s+la\s+fed",
            r"h\.4\.1\b",
        ),
    ),
    MacroSourceSpec(
        id="nyfed",
        nombre="Federal Reserve Bank of New York",
        fetcher="app.services.sofr_macro_service:get_sofr_indicators",
        ambitos=("cerebro",),
        keywords=(
            r"sofr\b",
            r"secured\s+overnight\s+financing\s+rate",
            r"(?:ny|new\s+york)\s+fed",
            r"reserva\s+federal\s+de\s+nueva\s+york",
        ),
    ),
    MacroSourceSpec(
        id="bls",
        nombre="Bureau of Labor Statistics",
        fetcher="app.services.bls_macro_service:get_bls_indicators",
        ambitos=("cerebro",),
        keywords=(
            r"bls\b",
            r"paro\s+(?:de|en)\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"unemployment\s+(?:rate\s+)?(?:in|of)\s+(?:the\s+)?(?:us|usa|united\s+states)",
            r"empleo\s+no\s+agr[ií]cola",
            r"n[oó]minas?\s+no\s+agr[ií]colas?",
            r"nonfarm",
            r"(?:cpi|ipc)\s+(?:de|en)\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"(?:us|usa|united\s+states)\s+cpi",
            r"inflaci[oó]n\s+(?:de|en)\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
        ),
    ),
    MacroSourceSpec(
        id="bea",
        nombre="Bureau of Economic Analysis",
        fetcher="app.services.bea_macro_service:get_bea_indicators",
        ambitos=("cerebro",),
        keywords=(
            r"bea\b",
            r"nipa\b",
            r"pib\s+(?:de\s+)?(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"producto\s+interior\s+bruto\s+(?:de\s+)?(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"gdp\s+(?:of\s+)?(?:the\s+)?(?:us|usa|united\s+states)",
        ),
    ),
    MacroSourceSpec(
        id="census",
        nombre="US Census Bureau",
        fetcher="app.services.census_macro_service:get_census_indicators",
        ambitos=("cerebro",),
        panorama=False,  # bloque estructural anual (población/ingresos/vivienda)
        keywords=(
            r"census\b",
            r"censo\b",
            r"censo\s+(?:de\s+)?(?:ee\.?\s*uu\.?|estados\s+unidos|usa|estadounidense)",
            r"poblaci[oó]n\s+de\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"ingreso\s+median[oa]\s+(?:del\s+hogar\s+)?(?:de|en)\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"vivienda\s+(?:de|en)\s+(?:ee\.?\s*uu\.?|estados\s+unidos|usa)",
            r"acs\b",
        ),
    ),
    MacroSourceSpec(
        id="cot_cftc",
        nombre="CFTC (Commitments of Traders)",
        fetcher="app.services.cot_macro_service:get_cot_indicators",
        ambitos=("cerebro",),
        panorama=False,  # posicionamiento semanal en 6 futuros: pregunta directa
        keywords=(
            r"cot\b",
            r"commitments?\s+of\s+traders",
            r"cftc\b",
            r"posicionamiento\s+(?:en\s+)?futuros",
            r"posicionamiento\s+de\s+(?:los\s+)?(?:especuladores|grandes\s+inversores)",
        ),
    ),
    MacroSourceSpec(
        id="oecd",
        nombre="OCDE",
        fetcher="app.services.oecd_macro_service:get_oecd_indicators",
        ambitos=("cerebro",),
        keywords=(
            r"ocde\b",
            r"oecd\b",
            r"paro\s+(?:de|en)\s+(?:espa[nñ]a|alemania|francia|reino\s+unido|m[eé]xico)",
            r"unemployment\s+(?:in|of)\s+(?:spain|germany|france|the\s+uk|mexico)",
        ),
    ),
    MacroSourceSpec(
        id="worldbank",
        nombre="Banco Mundial",
        fetcher="app.services.worldbank_macro_service:get_worldbank_indicators",
        ambitos=("cerebro",),
        panorama=False,  # 6 países × 4 indicadores anuales: inundaría el panorama
        keywords=(
            r"banco\s+mundial",
            r"world\s+bank",
            # PIB USA lo cubre BEA (trimestral, más fresco); aquí el resto.
            r"(?:pib|poblaci[oó]n|inflaci[oó]n|comercio\s+exterior)\s+de\s+"
            r"(?:espa[nñ]a|alemania|francia|reino\s+unido|m[eé]xico)",
        ),
    ),
    # P4: BIS y DBnomics (FMI WEO) tras flag de licencia en el panel; en el
    # Cerebro responden solo a su pregunta directa (panorama=False), nunca
    # al panorama general ni al pack de evidencia.
    MacroSourceSpec(
        id="bis",
        nombre="BIS (Banco de Pagos Internacionales)",
        fetcher="app.services.bis_macro_service:get_bis_indicators",
        ambitos=("cerebro",),
        panorama=False,
        keywords=(
            r"bis\b",
            r"banco\s+de\s+pagos\s+internacionales",
            r"bank\s+for\s+international\s+settlements",
            r"tipos?\s+oficial(?:es)?\s+(?:seg[uú]n\s+el\s+)?bis",
        ),
    ),
    # P11: bancos centrales nacionales con API oficial sin clave y licencia
    # de reuso acreditada (BoE OGL v3.0; Bundesbank ESCB citando fuente).
    # Solo pregunta directa: el panorama ya lleva BCE/Eurostat y el BIS
    # republica el tipo UK; aqui va la fuente primaria sin duplicar bloque.
    MacroSourceSpec(
        id="boe",
        nombre="Bank of England",
        fetcher="app.services.boe_macro_service:get_boe_indicators",
        ambitos=("cerebro",),
        panorama=False,
        keywords=(
            r"banco\s+de\s+inglaterra",
            r"bank\s+of\s+england",
            r"bank\s+rate",
            r"tipo\s+oficial\s+(?:del\s+)?(?:reino\s+unido|uk|brit[aá]nico)",
            r"(?:uk|british)\s+(?:official\s+rate|bank\s+rate)",
        ),
    ),
    MacroSourceSpec(
        id="bundesbank",
        nombre="Deutsche Bundesbank",
        fetcher="app.services.bundesbank_macro_service:get_bundesbank_indicators",
        ambitos=("cerebro",),
        panorama=False,
        keywords=(
            r"bundesbank",
            r"bund\s+a\s+10",
            r"bono\s+alem[aá]n\s+a\s+10",
            r"rendimiento\s+del\s+bund",
            r"(?:german\s+)?bund\s+(?:10|ten)[-\s]?year",
        ),
    ),
    MacroSourceSpec(
        id="dbnomics",
        nombre="FMI WEO vía DBnomics",
        fetcher="app.services.dbnomics_macro_service:get_dbnomics_indicators",
        ambitos=("cerebro",),
        panorama=False,
        keywords=(
            r"dbnomics",
            r"\bfmi\b",
            r"fondo\s+monetario\s+internacional",
            r"\bimf\b",
            r"world\s+economic\s+outlook",
            r"deuda\s+p[uú]blica\s+(?:de\s+)?(?:espa[nñ]a|alemania)\s+(?:seg[uú]n\s+el\s+)?(?:fmi|imf)",
        ),
    ),
)

#: Regex de "dame el panorama macro" SIN geografía: invoca todas las
#: fuentes del cerebro marcadas ``panorama=True`` (coyuntura: tipos,
#: crecimiento, mercado laboral, precios). Las estructurales/posicionamiento
#: (Census, World Bank, COT) responden a su pregunta directa.
MACRO_GENERAL_RE = re.compile(
    r"(?i)\b(?:contexto\s+macro|panorama\s+macro|situaci[oó]n\s+macro|"
    r"macro\s+(?:backdrop|context|outlook))\b"
)

#: Panorama macro EUROPEO explícito: solo las fuentes de coyuntura del área
#: euro. Se evalúa ANTES que MACRO_GENERAL_RE («contexto macro europeo»
#: también casa la forma genérica).
_MACRO_EU_GENERAL_RE = re.compile(
    r"(?i)\b(?:macro\s+europea|econom[ií]a\s+(?:del\s+)?(?:[aá]rea|zona)?\s*euro|"
    r"european\s+macro|(?:contexto|panorama|situaci[oó]n)\s+macro\s+europe[ao])\b"
)

#: Fuentes del panorama europeo explícito.
_EU_PANORAMA_IDS = frozenset({"ecb", "eurostat"})

#: Contexto EE. UU. explícito en la pregunta. Una pregunta así NUNCA la
#: responde una fuente europea: «tipos de interés del banco central de
#: Estados Unidos» casa la keyword «banco central» del BCE y sin esta
#: guarda enrutaría al BCE. Con ella, la pregunta solo enruta a fuentes
#: USA registradas o, si ninguna la cubre (p. ej. el tipo oficial de la
#: Fed, sin fuente registrada), sigue su ruta normal como antes.
_US_CONTEXT_RE = re.compile(
    r"(?i)\b(?:estados\s+unidos|ee\.?\s*uu\.?|usa|united\s+states"
    r"|fed|fomc|federal\s+reserve)(?![\w])"
)

#: Fuentes europeas que la guarda de contexto USA filtra.
_EU_ONLY_IDS = frozenset({"ecb", "eurostat"})


@dataclass(frozen=True)
class KeylessSourceSpec:
    """Ficha DECLARATIVA de una fuente sin clave (fase de migracion 1).

    No enruta preguntas del cerebro ni cablea conectores: es la ficha del
    catalogo (licencia/atribucion/etiqueta exigida) que la UI y la auditoria
    consultan. ``admite_clave_usuario`` es SIEMPRE False: una fuente sin
    clave oficial nunca acepta BYOK (Yahoo/stooq: solo ficha, nunca clave).
    """

    id: str
    nombre: str
    base_url: str | None
    #: "user_agent" = la fuente pide etiqueta de contacto en su politica
    #: publicada; "none" = abierta.
    auth_mode: str
    license_note: str
    #: URL de los terminos comprobados; None solo con atribucion
    #: "desconocido" y la nota explicando por que no hay fuente primaria.
    terms_url: str | None = None
    #: "si" | "no" | "condicional" | "desconocido", segun los terminos
    #: citados; "condicional" va con las condiciones en ``license_note``.
    atribucion_obligatoria: str = "desconocido"
    #: False = la licencia no permite redistribuir/mostrar los datos. En
    #: esta pieza el catalogo es DECLARATIVO y ningun listado ni cola lo
    #: consume todavia: el flag es el CONTRATO obligatorio para los
    #: consumidores futuros, que deben leer via ``visible_keyless_sources()``.
    visible_en_app: bool = True
    admite_clave_usuario: bool = False


KEYLESS_DATA_SOURCES: tuple[KeylessSourceSpec, ...] = (
    KeylessSourceSpec(
        id="gdelt",
        nombre="GDELT Project",
        base_url="https://api.gdeltproject.org/api/v2",
        auth_mode="none",
        license_note=(
            "Uso ilimitado y sin fee, incluido uso comercial"
            " (gdeltproject.org/about.html); la pagina no exige atribucion."
        ),
        terms_url="https://gdeltproject.org/about.html",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="sec_edgar",
        nombre="SEC EDGAR",
        base_url="https://data.sec.gov",
        auth_mode="user_agent",
        license_note=(
            "Politica publicada de la SEC: declarar User-Agent con contacto"
            " y no superar 10 req/s"
            " (sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)."
            " Es politica publicada; no afirmamos comportamiento observado"
            " de bloqueo."
        ),
        terms_url="https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="cnmv",
        nombre="CNMV",
        base_url="https://www.cnmv.es",
        auth_mode="user_agent",
        license_note=(
            "Uso privado libre; la difusion debe ser fiel y, si la"
            " informacion se vende o cede de forma no gratuita, hay que"
            " informar de que puede obtenerse gratis en la web de la CNMV;"
            " los calculos propios se pueden difundir (nota legal CNMV)."
            " Condiciones: distribucion fiel sin manipular y, solo si se"
            " vende o cede de pago, informacion previa al comprador."
        ),
        terms_url="https://www.cnmv.es/portal/utilidades/notalegal?lang=es",
        atribucion_obligatoria="condicional",
    ),
    KeylessSourceSpec(
        id="esef",
        nombre="ESEF (filings.xbrl.org)",
        base_url="https://filings.xbrl.org",
        auth_mode="none",
        license_note=(
            "Paquetes ESEF publicos via filings.xbrl.org (indice de XBRL"
            " International); no se han hallado terminos de reuso"
            " publicados en su pagina de documentacion."
        ),
        terms_url="https://filings.xbrl.org/docs/about",
        atribucion_obligatoria="desconocido",
        # P11: sin terminos de reuso publicados, la ficha no es mostrable;
        # ESEF sigue catalogado sin servir hasta cerrar derechos (P4).
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="amf_vad",
        nombre="AMF (ventas en corto, Francia)",
        base_url="https://www.data.gouv.fr",
        auth_mode="none",
        license_note=(
            "Mentions legales de la AMF: reutilizacion solo para fines"
            " personales, educativos, asociativos o profesionales; excluido"
            " todo uso comercial o publicitario salvo consulta previa."
            " Atribucion obligatoria: la reproduccion electronica debe"
            " citar fuente, fecha y copyright de la AMF; en papel, citar"
            " el sitio."
        ),
        terms_url="https://www.amf-france.org/fr/mentions-legales-et-editoriales",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="fca_nsm",
        nombre="FCA National Storage Mechanism",
        base_url="https://data.fca.org.uk",
        auth_mode="none",
        license_note=(
            "NSM Terms of Use: el material puede usarse para cualquier fin"
            " licito; prohibido usar el nombre o logo de la FCA."
        ),
        terms_url="https://data.fca.org.uk/artefacts/NSM_Terms_of_Use.pdf",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="stooq",
        nombre="stooq",
        base_url="https://stooq.com",
        auth_mode="none",
        license_note=(
            "stooq terms sec. 5.3: redistribuir los datos no esta permitido"
            " sin el consentimiento de Stooq. Sin ese consentimiento no se"
            " pueden mostrar a usuarios: ficha excluida/no mostrable."
            " Sin clave oficial: nunca BYOK."
        ),
        terms_url="https://stooq.com/terms.html",
        atribucion_obligatoria="desconocido",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="yahoo",
        nombre="Yahoo Finance",
        base_url="https://query1.finance.yahoo.com",
        auth_mode="user_agent",
        license_note=(
            "Los terminos de Yahoo prohiben recoger datos por medios"
            " automatizados sin permiso expreso previo (otos, d.ix) y"
            " cualquier reuso con fines comerciales (otos, h). Un"
            " User-Agent no es permiso contractual: sin permiso expreso,"
            " ficha excluida/no mostrable. Sin API oficial: nunca BYOK ni"
            " clave."
        ),
        terms_url="https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
        atribucion_obligatoria="desconocido",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="damodaran",
        nombre="Damodaran (NYU Stern)",
        base_url="https://pages.stern.nyu.edu",
        auth_mode="none",
        license_note=(
            "Pagina de datos de A. Damodaran: la atribucion es agradecida"
            " (opcional) y pide no vender los datos."
        ),
        terms_url="https://pages.stern.nyu.edu/~adamodar/New_Home_Page/data.html",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="house_ptr",
        nombre="US House PTR (disclosures-clerk)",
        base_url="https://disclosures-clerk.house.gov",
        auth_mode="none",
        license_note=(
            "Declaraciones publicas de la Camara de EE.UU.; terminos no"
            " verificados: disclosures.house.gov devolvio HTTP 503 al"
            " comprobarlo (2026-12-08)."
        ),
        terms_url="https://disclosures.house.gov/",
        atribucion_obligatoria="desconocido",
    ),
    KeylessSourceSpec(
        id="subtel",
        nombre="Subtel (Chile)",
        base_url=None,
        auth_mode="none",
        license_note=(
            "Conjuntos de Subtel en datos.gob.cl con licencia por conjunto"
            " (el grupo de comunicaciones lista licencias CC, incluida"
            " CC-NC: sin uso comercial); verificar la de cada conjunto."
        ),
        terms_url="https://datos.gob.cl/es/group/comunicaciones?organization=subsecretaria_de_telecomunicaciones",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="ir_rss",
        nombre="Paginas IR y feeds RSS de emisores",
        base_url=None,
        auth_mode="user_agent",
        license_note=(
            "Contenido publico de cada emisor; los terminos son los de cada"
            " pagina de relaciones con inversores: sin fuente primaria"
            " unica que citar."
        ),
        terms_url=None,
        atribucion_obligatoria="desconocido",
    ),
    KeylessSourceSpec(
        id="official_fx",
        nombre="Tipos de cambio oficiales (bancos centrales)",
        base_url=None,
        auth_mode="none",
        license_note=(
            "Politica de reuso del ESCB (BCE): reutilizacion gratuita con"
            " la condicion de citar la fuente (p. ej. 'Source: ECB"
            " statistics') y no modificar las series."
        ),
        terms_url="https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="bde",
        nombre="Banco de España (Estadísticas)",
        base_url="https://app.bde.es/bierest/resources/srdatosapp",
        auth_mode="none",
        license_note=(
            "API JSON sin clave; Catálogo de Datos con licencias abiertas"
            " CC BY 4.0 por conjunto, citando la fuente. Ojo terceros:"
            " el FX es espejo del BCE y la redistribución comercial del"
            " euríbor vía BdE no está acreditada (tras flag de licencia)."
        ),
        terms_url="https://www.bde.es/webbe/es/estadisticas/recursos/api-estadisticas-bde.html",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="macro_calendar",
        nombre="Calendario macro oficial (BLS y analogos)",
        base_url="https://www.bls.gov",
        auth_mode="user_agent",
        license_note=(
            "API publica del BLS abierta (v1 sin registro,"
            " bls.gov/developers); organismo federal de EE.UU. (dominio"
            " publico, 17 USC 105)."
        ),
        terms_url="https://www.bls.gov/developers/",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="bis",
        nombre="BIS Data Portal (WS_CBPOL)",
        base_url="https://stats.bis.org/api/v2",
        auth_mode="none",
        license_note=(
            "API SDMX sin clave; terminos del BIS (data.bis.org/help/legal, "
            "leidos 2026-12-14): uso sin restriccion citando al BIS, sin "
            "sugerir respaldo, traduccion declarada no oficial y, en "
            "producto comercial, sin cargo adicional a los usuarios. Por "
            "esa clausula el panel va tras flag propio apagado."
        ),
        terms_url="https://data.bis.org/help/legal",
        atribucion_obligatoria="si",
    ),

    KeylessSourceSpec(
        id="gleif",
        nombre="GLEIF (registro LEI)",
        base_url="https://api.gleif.org/api/v1",
        auth_mode="none",
        license_note=(
            "API sin clave (60 req/min por usuario); LEI y datos de "
            "referencia bajo CC0 1.0: reuso y redistribucion libres, "
            "tambien comercial. Sin reclamar derechos sobre los datos ni "
            "sugerir respaldo de GLEIF; su marca/logo exige contacto."
        ),
        terms_url="https://www.gleif.org/en/meta/lei-data-terms-of-use",
        atribucion_obligatoria="no",
    ),
    KeylessSourceSpec(
        id="esma_firds",
        nombre="ESMA FIRDS (referencia de instrumentos)",
        base_url="https://registers.esma.europa.eu",
        auth_mode="none",
        license_note=(
            "Registro publico sin clave; el aviso legal de ESMA autoriza "
            "reproducir la informacion citando la fuente, y el material "
            "transformado debe declarar que se redacto con material de "
            "ESMA sin su respaldo. El testigo ISIN/MIC va tras flag."
        ),
        terms_url="https://www.esma.europa.eu/about-esma/legal-notice-and-data-protection",
        atribucion_obligatoria="si",
    ),
    # P11 emisores ETF: los ficheros de holdings son publicos para el
    # inversor, pero los terminos del emisor limitan el uso a personal/
    # interno y no conceden redistribucion en una app: fichas NO
    # mostrables y sin ingesta nueva. La via oficial redistribuible para
    # fondos US es SEC N-PORT (EDGAR), ya cableada.
    KeylessSourceSpec(
        id="etf_ishares",
        nombre="iShares / BlackRock (holdings de emisor)",
        base_url="https://www.ishares.com",
        auth_mode="none",
        license_note=(
            "Terminos web iShares UK: uso personal e interno, no "
            "comercial salvo asesoramiento a clientes; los holdings de "
            "fondos con indice MSCI exigen permiso escrito para "
            "reproducirlos o distribuirlos. Condiciones: sin permiso "
            "escrito no se ingiere ni se muestra."
        ),
        terms_url="https://www.ishares.com/uk/individual/en/insights",
        atribucion_obligatoria="condicional",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="etf_vanguard",
        nombre="Vanguard (holdings de emisor)",
        base_url="https://www.vanguard.com",
        auth_mode="none",
        license_note=(
            "Terminos Vanguard: licencia limitada a uso personal, "
            "informativo y no comercial; prohibido copiar, distribuir o "
            "explotar datos del sitio sin autorizacion escrita. "
            "Condiciones: sin autorizacion escrita no se ingiere ni se "
            "muestra."
        ),
        terms_url="https://investmentonly.vanguard.com/iio/html/TermsAndConditions.html",
        atribucion_obligatoria="condicional",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="etf_spdr",
        nombre="SPDR / State Street (holdings de emisor)",
        base_url="https://www.ssga.com",
        auth_mode="none",
        license_note=(
            "Copyright SSGA: prohibido reproducir, transmitir o usar el "
            "contenido con fines publicos o comerciales sin permiso "
            "previo escrito. Condiciones: sin permiso escrito no se "
            "ingiere ni se muestra."
        ),
        terms_url="https://www.ssga.com/ch/en_gb/footer/copyright",
        atribucion_obligatoria="condicional",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="etf_amundi_xtrackers",
        nombre="Amundi / Xtrackers-DWS (holdings de emisor)",
        base_url=None,
        auth_mode="none",
        license_note=(
            "Holdings publicos de emisor UCITS; terminos de reuso no "
            "verificados en fuente primaria unica: sin fuente primaria "
            "que citar, no se ingiere ni se muestra hasta leerlos."
        ),
        terms_url=None,
        atribucion_obligatoria="desconocido",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="etf_tematicos_emisor",
        nombre="Emisores ETF tematicos ya ingeridos (Procure/Tema/VanEck)",
        base_url=None,
        auth_mode="none",
        license_note=(
            "Holdings ya ingeridos para tira de noticias y look-through "
            "de cartera; terminos de reuso de cada emisor sin acreditar "
            "y sin fuente primaria unica que citar: revisar derechos "
            "antes de cobrar o de ampliar su superficie."
        ),
        terms_url=None,
        atribucion_obligatoria="desconocido",
        visible_en_app=False,
    ),
    KeylessSourceSpec(
        id="boe",
        nombre="Bank of England Database (IADB)",
        base_url="https://www.bankofengland.co.uk/boeapps/database",
        auth_mode="none",
        license_note=(
            "CSV sin clave; datos de la Database bajo UK Open Government "
            "Licence v3.0 citando la fuente. Excluidas las series de tipo "
            "de cambio de terceros y SONIA (atribucion propia del Banco): "
            "solo se sirve IUDBEDR, dato propio del Banco."
        ),
        terms_url="https://www.bankofengland.co.uk/boeapps/database/",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="bundesbank",
        nombre="Deutsche Bundesbank (API SDMX)",
        base_url="https://api.statistiken.bundesbank.de/rest",
        auth_mode="none",
        license_note=(
            "API SDMX sin clave; estadisticas publicas del ESCB "
            "reutilizables gratis citando la fuente y sin modificarlas. "
            "El reuso libre no cubre datos de terceros (p. ej. IPC de "
            "Destatis en la misma API): solo series propias (BBSIS)."
        ),
        terms_url="https://api.statistiken.bundesbank.de/doc/index.html",
        atribucion_obligatoria="si",
    ),
    KeylessSourceSpec(
        id="dbnomics",
        nombre="DBnomics (espejo; serie FMI WEO verificada)",
        base_url="https://api.db.nomics.world/v22",
        auth_mode="none",
        license_note=(
            "API sin clave, pero DBnomics no concede derechos: cada serie "
            "conserva los terminos de su proveedor. Solo se sirve la serie "
            "verificada IMF/WEO GGXWDG_NGDP (ESP/DEU); terminos del FMI: "
            "reuso con cita 'Source: International Monetary Fund, World "
            "Economic Outlook Database' y permiso previo para reuso "
            "comercial (copyright@imf.org). Panel tras flag propio apagado."
        ),
        terms_url="https://www.imf.org/en/About/copyright-and-terms",
        atribucion_obligatoria="si",
    ),
)


def visible_keyless_sources() -> tuple[KeylessSourceSpec, ...]:
    """Interfaz de lectura del catalogo para consumidores FUTUROS.

    Pieza 5 es declarativa: hoy ningun listado de la app ni cola de
    ingestion consume este catalogo, asi que esta funcion no tiene callers
    fuera de tests. Cuando un consumidor se cablee, DEBE usar esta funcion
    (contrato pineado por test): las fichas cuya licencia prohibe
    redistribuir o automatizar sin permiso (stooq, Yahoo) quedan fuera.
    Las rutas que sirven cotizaciones con conectores vivos de Yahoo/stooq
    son infra de mercado anterior a este catalogo y se migran en su propia
    fase; esta pieza no las toca.
    """
    return tuple(ficha for ficha in KEYLESS_DATA_SOURCES if ficha.visible_en_app)


def resolve_fetcher(spec: MacroSourceSpec) -> Callable[[], Awaitable[dict[str, Any]]]:
    """Importa perezosamente el fetcher declarado (facilita el monkeypatch en tests)."""
    module_name, func_name = spec.fetcher.split(":")
    module = importlib.import_module(module_name)
    return getattr(module, func_name)


#: Fuentes del pack de evidencia macro (tesis v2 y régimen). SOLO las que
#: ya estaban aprobadas para ese flujo (BCE + Eurostat); las filas nuevas
#: del cerebro NO se cuelan en la tesis: hay un test que pinea este conjunto.
EVIDENCE_SOURCES: tuple[MacroSourceSpec, ...] = tuple(
    spec for spec in MACRO_SOURCES if "evidencia" in spec.ambitos
)


def sources_for_question(question: str) -> list[MacroSourceSpec]:
    """Fuentes del cerebro que la pregunta invoca (vacía = no es su ruta).

    - Panorama europeo explícito -> BCE + Eurostat.
    - Panorama general sin geografía -> todas las de ``panorama=True``.
    - Pregunta directa -> las fuentes cuya keyword casa; con contexto USA
      explícito las fuentes europeas quedan filtradas (una pregunta de EE.
      UU. nunca la responde el BCE/Eurostat).
    """
    text = (question or "").strip()
    if not text:
        return []
    cerebro = [spec for spec in MACRO_SOURCES if "cerebro" in spec.ambitos]
    if _MACRO_EU_GENERAL_RE.search(text):
        return [spec for spec in cerebro if spec.id in _EU_PANORAMA_IDS]
    if MACRO_GENERAL_RE.search(text):
        return [spec for spec in cerebro if spec.panorama]
    matched = [spec for spec in cerebro if spec.pattern.search(text)]
    if _US_CONTEXT_RE.search(text):
        matched = [spec for spec in matched if spec.id not in _EU_ONLY_IDS]
    return matched


def period_label(indicator: dict[str, Any]) -> str | None:
    """Periodo legible: el texto de la fuente si lo trae, si no el crudo."""
    return indicator.get("periodo_texto") or indicator.get("periodo")


def indicator_line(indicator: dict[str, Any], *, english: bool) -> str:
    """Una cifra con su fuente, su periodo y su aviso: nunca una cifra desnuda.

    Sin valor (sin_datos / no_disponible) NO se muestra cifra: se declara el
    aviso literal de la fuente. Con valor pero desfasado, la cifra se muestra
    Y el aviso viaja en la misma linea (avisar en vez de ocultar).
    """
    nombre = indicator.get("nombre") or indicator.get("id") or "?"
    fuente = indicator.get("fuente") or "?"
    aviso = indicator.get("aviso")
    valor = indicator.get("valor")
    estado = indicator.get("estado")
    if valor is None or estado not in ESTADOS_CON_CIFRA:
        if english:
            return f"{nombre}: no figure ({fuente}). {aviso or ''}".strip()
        return f"{nombre}: sin cifra ({fuente}). {aviso or ''}".strip()
    periodo = period_label(indicator)
    unidad = indicator.get("unidad") or ""
    if english:
        line = f"{nombre}: {valor} {unidad}".strip()
        if periodo:
            line += f", period {periodo}"
        line += f" (source: {fuente})."
    else:
        line = f"{nombre}: {valor} {unidad}".strip()
        if periodo:
            line += f", periodo {periodo}"
        line += f" (fuente: {fuente})."
    if aviso:
        line += f" {aviso}"
    return line
