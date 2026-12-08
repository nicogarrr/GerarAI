"""Registro único de fuentes macro oficiales que el Cerebro lee en vivo.

El Cerebro (y el pack de evidencia macro) solo conocen el CONTRATO de este
registro, nunca la fuente concreta: cada entrada declara cómo se pide la
fuente y bajo qué palabras la pregunta la invoca. Una fuente nueva (COT,
BEA, Census, SimFin, Treasury, SOFR, NFCI, World Bank, OCDE...) entra como
una fila más en ``MACRO_SOURCES`` cuando su servicio cumple el contrato;
no se cablea nada por fuente en el cerebro.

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
        ),
    ),
)

#: Regex de "dame el panorama macro europeo": invoca TODAS las fuentes.
MACRO_GENERAL_RE = re.compile(
    r"(?i)\b(?:contexto\s+macro|panorama\s+macro|situaci[oó]n\s+macro|"
    r"macro\s+europea|econom[ií]a\s+(?:del\s+)?(?:[aá]rea|zona)?\s*euro|"
    r"european\s+macro|macro\s+(?:backdrop|context|outlook))\b"
)

# Lo macro europeo NO es la Fed ni el Tesoro USA: esas preguntas no enrutan
# aqui (las cubren las rutas guardadas / FRED del snapshot).
_MACRO_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:fed|fomc|federal\s+reserve|treasury|tesoro\s+(?:de\s+)?(?:eeuu|usa)|"
    r"estados\s+unidos|eeuu|u\.?s\.?\s+(?:economy|rates?|treasury))\b"
)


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


def sources_for_question(question: str) -> list[MacroSourceSpec]:
    """Fuentes registradas que la pregunta invoca (vacia = no es macro europea)."""
    text = (question or "").strip()
    if not text or _MACRO_EXCLUDE_RE.search(text):
        return []
    if MACRO_GENERAL_RE.search(text):
        return list(MACRO_SOURCES)
    return [spec for spec in MACRO_SOURCES if spec.pattern.search(text)]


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
