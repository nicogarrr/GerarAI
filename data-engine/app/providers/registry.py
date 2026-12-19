"""Inventario central de proveedores (auditoría 3, hueco P1 nº 7).

Una ficha por proveedor: qué da, cuota/límite, TTL/cadencia, fallback
y qué pasa si cae. La ficha es ESTÁTICA (lo que se sabe del proveedor
y del contrato); la salud EN VIVO vive en
``app.services.data_source_health`` y se une a esta ficha por
``health_key``. Una ficha con ``health_key=None`` es un proveedor sin
circuito en el registro de salud: pendiente de alta, declarado aquí
para que no sea invisible.

Fuentes de cada campo (nada inventado):

- Cuotas/límites: notas de licencia del propio conector
  (``app/services/connectors/*.py``) o ``docs/ROTACION_CLAVES.md``.
  Sin cifra en el repo → «verificar» con dónde mirarlo.
- Cadencias: ``app/workers/scheduler.py`` (jobs) y los TTL del código
  (``news_rag`` 90 días, half-life 30 días).
- Fallbacks: ``data_source_health.py`` (``fallback_automatic`` solo
  cuando hay código que EJECUTA el respaldo) y
  ``docs/AI_PROVIDER_STRATEGY.md`` (cadena LLM).
- Antigüedad: política del panel de salud
  (``source_freshness_watchdog``): precios 4 d, noticias 7 d,
  documentos 30 d, fundamentales 90 d. Las fuentes macro no tienen
  techo en el panel: su servicio marca ``desfasado``/``sin_datos`` con
  aviso literal (``macro_source_registry.indicator_line``).
"""

from __future__ import annotations

from dataclasses import dataclass

#: Techos de frescura del panel de salud, por capa (source_freshness_watchdog).
STALE_PRECIOS = "panel de salud: capa precios, stale a los 4 días sin escritura"
STALE_NOTICIAS = "panel de salud: capa noticias, stale a los 7 días sin escritura"
STALE_DOCUMENTOS = "panel de salud: capa documentos, stale a los 30 días sin escritura"
STALE_FUNDAMENTALES = "panel de salud: capa fundamentales, stale a los 90 días sin escritura"
STALE_MACRO = (
    "sin techo en el panel: el servicio marca estado desfasado/sin_datos "
    "con aviso literal (macro_source_registry.indicator_line)"
)


@dataclass(frozen=True)
class ProviderCard:
    """Ficha estática de un proveedor."""

    key: str
    name: str
    #: macro | precios | noticias | filings | cripto | llm | almacen
    area: str
    #: Qué dato entrega.
    provides: str
    #: Cuota o límite conocido; «verificar» si no hay cifra en el repo.
    quota_limit: str
    #: Cadencia de ingesta o TTL del dato servido.
    cadence_ttl: str
    #: Respaldo declarado (nombre) o «ninguno».
    fallback: str
    #: True solo si hay código que EJECUTA el respaldo al fallar.
    fallback_automatic: bool = False
    #: Qué pasa si cae (comportamiento observado o declarado).
    if_down: str = ""
    #: Política de antigüedad aplicable al dato servido.
    stale_policy: str = ""
    #: Módulo del repo que lo consume.
    source: str = ""
    #: Clave en DataSourceHealthRegistry; None = sin circuito (pendiente de alta).
    health_key: str | None = None


# fmt: off
PROVIDER_INVENTORY: tuple[ProviderCard, ...] = (
    # ---------------------------------------------------------------- macro
    ProviderCard(
        key="nyfed", name="Federal Reserve Bank of New York (SOFR)",
        area="macro", provides="SOFR y medias SOFR (tipos overnight del Tesoro)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial diaria (día hábil); lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/nyfed_sofr.py",
        health_key="nyfed",
    ),
    ProviderCard(
        key="fed_iorb", name="Federal Reserve (IORB, H.15/PRATES)",
        area="macro", provides="Tipo IORB (interés sobre saldos de reserva)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial diaria (día hábil); ZIP PRATES bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/fed_iorb.py",
        health_key="fed_iorb",
    ),
    ProviderCard(
        key="fed_h41", name="Board of Governors (H.4.1)",
        area="macro", provides="Balance semanal de la Fed; liquidez neta semanal",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial semanal (jueves); lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/fed_h41.py",
        health_key="fed_h41",
    ),
    ProviderCard(
        key="treasury", name="US Department of the Treasury (curva)",
        area="macro", provides="Curva diaria de tipos del Tesoro (CSV)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial diaria; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/treasury_csv.py",
        health_key="treasury",
    ),
    ProviderCard(
        key="treasury_auctions", name="TreasuryDirect (subastas)",
        area="macro", provides="Resultados de subastas recientes finalizadas",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="tras cada subasta; ventana de resultados bajo demanda",
        fallback="ninguno",
        if_down="status unavailable con aviso: TreasuryDirect no devuelve resultados verificables",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/treasurydirect_auctions.py",
        health_key="treasury_auctions",
    ),
    ProviderCard(
        key="ecb", name="Banco Central Europeo",
        area="macro", provides="Tipos del BCE, euríbor, bono AAA",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial periódica; lectura en vivo bajo demanda",
        fallback="cached_fx (declarado, NO automático: mecanismo inexistente)",
        if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/ecb.py",
        health_key="ecb",
    ),
    ProviderCard(
        key="ecb_data", name="BCE Data Portal",
        area="macro", provides="Series estadísticas del BCE (Data Portal)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial periódica; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/ecb_data.py",
        health_key="ecb_data",
    ),
    ProviderCard(
        key="bde", name="Banco de España (series)",
        area="macro", provides="Deuda PDE, déficit, bono ES 10a y FX oficial (tras flag); euríbor segregado tras flag de licencia",
        quota_limit="sin clave, sin límite publicado; CC BY 4.0 por conjunto citando la fuente",
        cadence_ttl="publicación oficial diaria/trimestral; apagado por defecto (GERARAI_BDE_MACRO_ENABLED), caché 6 h y ≥1 s entre peticiones",
        fallback="ninguno (el FX es espejo del BCE, no respaldo independiente)",
        if_down="flag apagado o sin cifra, error explícito (fail-closed)",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/bde.py",
        health_key="bde",
    ),
    ProviderCard(
        key="eurostat", name="Eurostat",
        area="macro", provides="Paro y PIB del área euro y de España (comparativa)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial periódica; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/eurostat.py",
        health_key="eurostat",
    ),
    ProviderCard(
        key="ine", name="Instituto Nacional de Estadística (INE)",
        area="macro", provides="IPC, PIB y EPA/paro de España (Tempus, tras flag)",
        quota_limit="sin clave, sin límite publicado; CC BY 4.0 citando al INE",
        cadence_ttl="publicación oficial mensual/trimestral; apagado por defecto (GERARAI_INE_MACRO_ENABLED)",
        fallback="ninguno", if_down="flag apagado o sin cifra, error explícito (fail-closed)",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/ine.py",
        health_key="ine",
    ),
    ProviderCard(
        key="bls", name="Bureau of Labor Statistics",
        area="macro", provides="Paro, nóminas no agrícolas, CPI de EE. UU.",
        quota_limit="API pública v1 sin registro",
        cadence_ttl="publicación oficial mensual; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/bls.py",
        health_key="bls",
    ),
    ProviderCard(
        key="bea", name="Bureau of Economic Analysis",
        area="macro", provides="PIB de EE. UU. (NIPA)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial trimestral; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/bea_nipa.py",
        health_key="bea",
    ),
    ProviderCard(
        key="census", name="US Census Bureau (ACS)",
        area="macro", provides="Población, ingresos y vivienda (estructural anual)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial anual; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/census_acs.py",
        health_key="census",
    ),
    ProviderCard(
        key="cot_cftc", name="CFTC (Commitments of Traders)",
        area="macro", provides="Posicionamiento semanal en 6 futuros",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial semanal; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/cot_cftc.py",
        health_key="cot_cftc",
    ),
    ProviderCard(
        key="oecd", name="OCDE",
        area="macro", provides="Tasa de paro armonizada (ES/DE/FR/UK/MX)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial periódica; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/oecd_sdmx.py",
        health_key="oecd",
    ),
    ProviderCard(
        key="worldbank", name="Banco Mundial (WDI)",
        area="macro", provides="PIB, población, inflación, comercio (ES/DE/FR/UK/MX)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial anual; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/worldbank.py",
        health_key="worldbank",
    ),
    ProviderCard(
        key="bis", name="BIS (WS_CBPOL)",
        area="macro", provides="Tipos oficiales de bancos centrales (EE. UU./Reino Unido/zona euro)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial diaria; lectura en vivo bajo demanda, caché 6 h",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/bis_sdmx.py",
        health_key="bis",
    ),
    ProviderCard(
        key="boe", name="Bank of England (Database IADB)",
        area="macro", provides="Bank Rate oficial del Reino Unido (IUDBEDR, diario)",
        quota_limit="sin clave, sin límite publicado; OGL v3.0 citando la fuente",
        cadence_ttl="publicación oficial diaria (día hábil); lectura en vivo bajo demanda, caché 6 h",
        fallback="ninguno (el BIS republica el tipo UK con retraso, no es respaldo automático)",
        if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/boe_iadb.py",
        health_key="boe",
    ),
    ProviderCard(
        key="bundesbank", name="Deutsche Bundesbank (API SDMX)",
        area="macro", provides="Rendimiento del Bund a 10 años (BBSIS, diario)",
        quota_limit="sin clave, sin límite publicado; reuso ESCB citando la fuente, sin datos de terceros",
        cadence_ttl="publicación oficial diaria (día hábil); lectura en vivo bajo demanda, caché 6 h",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/bundesbank_sdmx.py",
        health_key="bundesbank",
    ),
    ProviderCard(
        key="dbnomics", name="DBnomics (serie FMI WEO verificada)",
        area="macro", provides="Deuda pública bruta % PIB, último año cerrado (España/Alemania, FMI WEO)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="WEO semestral (abril/octubre); lectura en vivo bajo demanda, caché 24 h",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/dbnomics.py",
        health_key="dbnomics",
    ),
    ProviderCard(
        key="fred", name="FRED (St. Louis Fed)",
        area="macro", provides="Series macroeconómicas FRED",
        quota_limit="clave API según plan; sin cifra en el repo: verificar en fred.stlouisfed.org",
        cadence_ttl="publicación oficial por serie; lectura en vivo bajo demanda",
        fallback="ninguno", if_down="sin cifra, estado no_disponible con aviso literal",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/fred.py",
        health_key="fred",
    ),
    ProviderCard(
        key="fomc_calendar", name="Federal Reserve (calendario FOMC)",
        area="macro", provides="Calendario de reuniones FOMC",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial por reunión; lectura bajo demanda",
        fallback="ninguno", if_down="sin calendario, con aviso",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/macro_calendar.py",
        health_key="fomc_calendar",
    ),
    ProviderCard(
        key="bls_calendar", name="BLS (calendario de publicaciones)",
        area="macro", provides="Calendario de publicaciones del BLS",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial por dato; lectura bajo demanda",
        fallback="ninguno", if_down="sin calendario, con aviso",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/macro_calendar.py",
        health_key="bls_calendar",
    ),
    ProviderCard(
        key="official_fx", name="Tipos de cambio oficiales (bancos centrales)",
        area="macro", provides="Tipos de cambio oficiales (NBG Georgia, CBC Taiwán)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación oficial diaria; lectura bajo demanda",
        fallback="ninguno", if_down="sin tipo, con aviso",
        stale_policy=STALE_MACRO,
        source="app/services/connectors/official_fx.py",
        health_key="official_fx",
    ),
)
# fmt: on

# fmt: off
PROVIDER_INVENTORY += (
    # -------------------------------------------------------------- precios
    ProviderCard(
        key="yahoo_finance", name="Yahoo Finance",
        area="precios", provides="Cotizaciones, fundamentales, radar y calendario (sin API oficial)",
        quota_limit="sin API oficial y sin límite publicado; términos prohíben scraping sin permiso",
        cadence_ttl="lectura en vivo bajo demanda; backfills periódicos",
        fallback="alpha_vantage (declarado, NO automático: sin consumidores)",
        if_down="respuesta vacía o sin cifra; incidente medido: FMP/yahoo_intraday "
        "paradas semanas en oct-2026 sin aviso (hoy las cubre el watchdog de frescura)",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/yahoo.py",
        health_key="yahoo_finance",
    ),
    ProviderCard(
        key="yahoo_quotesummary", name="Yahoo Finance (quoteSummary)",
        area="precios",
        provides="Insiders de Canadá y datos quoteSummary con crumb "
        "(fuente no oficial; SEDI es la verdad oficial de consulta manual)",
        quota_limit="sin API oficial y sin límite publicado; términos prohíben scraping sin permiso",
        cadence_ttl="ingesta programada de insiders CA (ingest_ca_insider_yahoo); lectura bajo demanda",
        fallback="ninguno",
        if_down="circuito propio: un 429 del flujo de crumb abre este carril "
        "sin degradar el banner de precios ni bloquear el chart (19-dic-2026)",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/ca_insider_yahoo.py",
        health_key="yahoo_quotesummary",
    ),
    ProviderCard(
        key="twelvedata", name="Twelve Data",
        area="precios", provides="FX (tipos de cambio) para ingesta",
        quota_limit="según plan contratado; sin cifra en el repo: verificar en twelvedata.com/pricing",
        cadence_ttl="ingesta FX periódica (ver scheduler: twelvedata_fx_ingest)",
        fallback="ninguno",
        if_down="sin tipos nuevos; la ingesta registra el fallo y no inventa el último",
        stale_policy=STALE_PRECIOS,
        source="app/services/twelvedata_fx_ingest.py",
        health_key="twelvedata",
    ),
    ProviderCard(
        key="finnhub", name="Finnhub",
        area="precios", provides="Perfiles y backfill de empresas",
        quota_limit="clave API según plan; sin cifra en el repo: verificar en finnhub.io",
        cadence_ttl="backfill diario 04:50 (finnhub_profile_backfill_daily)",
        fallback="ninguno", if_down="backfill sin filas nuevas, con registro del fallo",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/finnhub.py",
        health_key="finnhub",
    ),
    ProviderCard(
        key="fmp", name="Financial Modeling Prep",
        area="precios", provides="Cotizaciones y fundamentales",
        quota_limit="clave API según plan; sin cifra en el repo: verificar en financialmodelingprep.com",
        cadence_ttl="lectura en vivo bajo demanda; backfills periódicos",
        fallback="ninguno",
        if_down="respuesta vacía o sin cifra; incidente medido: FMP parada semanas "
        "en oct-2026 sin aviso (hoy la cubre el watchdog de frescura)",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/fmp.py",
        health_key="fmp",
    ),
    ProviderCard(
        key="alpha_vantage", name="Alpha Vantage",
        area="precios", provides="Respaldo declarado de Yahoo (sin consumidores hoy)",
        quota_limit="clave API según plan (típicamente 25 req/día en free); "
        "sin cifra en el repo: verificar",
        cadence_ttl="bajo demanda",
        fallback="ninguno", if_down="sin dato; el respaldo yahoo->alpha_vantage no se ejecuta",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/alpha_vantage.py",
        health_key="alpha_vantage",
    ),
    ProviderCard(
        key="marketstack", name="Marketstack",
        area="precios", provides="SIN CONSUMIDOR en main: solo queda la clave "
        "histórica en docs/ROTACION_CLAVES.md",
        quota_limit="sin consumidor: no aplicable; si se reactiva, verificar plan en marketstack.com",
        cadence_ttl="sin consumidor",
        fallback="ninguno", if_down="no aplicable (sin consumidor)",
        stale_policy=STALE_PRECIOS,
        source="docs/ROTACION_CLAVES.md (sin código en app/)",
        health_key=None,  # pendiente de alta en data_source_health (si se reactiva)
    ),
    ProviderCard(
        key="stooq", name="stooq",
        area="precios", provides="Cotizaciones (ficha no mostrable: la licencia "
        "prohíbe redistribuir sin consentimiento)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="lectura bajo demanda",
        fallback="ninguno", if_down="sin dato; la ficha está excluida de la app (visible_en_app=False)",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/stooq.py",
        health_key="stooq",
    ),
    ProviderCard(
        key="damodaran", name="Damodaran (NYU Stern)",
        area="precios", provides="ERP y datos de valoración (página de A. Damodaran)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="lectura bajo demanda; actualización por publicación del autor",
        fallback="settings_erp",
        fallback_automatic=True,
        if_down="WACC vuelve al ERP de settings declarando procedencia",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/damodaran.py",
        health_key="damodaran",
    ),
    ProviderCard(
        key="openfigi", name="OpenFIGI",
        area="precios", provides="Identificadores FIGI de instrumentos",
        quota_limit="Mapping: 25 peticiones/min por IP y 10 trabajos/petición sin clave; "
        "250 peticiones/min por clave y 100 trabajos/petición con clave gratuita "
        "(https://www.openfigi.com/api/documentation)",
        cadence_ttl="enriquecimiento manual (--enrich-openfigi); no se consulta en el refresco semanal",
        fallback="ninguno", if_down="sin identificador, con aviso",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/openfigi.py",
        health_key="openfigi",
    ),
    # ------------------------------------------------------------- noticias
    ProviderCard(
        key="rss", name="Feeds RSS/Atom",
        area="noticias", provides="Titulares de emisores y medios (feeds RSS)",
        quota_limit="sin clave, sin límite publicado (pacing por feed)",
        cadence_ttl="barrido RSS 15 min (rss_refresh); noticias seguidas 30 min (news_refresh)",
        fallback="ninguno", if_down="sin titulares nuevos; el actor registra el fallo",
        stale_policy=STALE_NOTICIAS,
        source="app/services/connectors/rss.py",
        health_key="rss",
    ),
    ProviderCard(
        key="gdelt", name="GDELT Project",
        area="noticias", provides="Noticias globales (DOC 2.0) para universo y macro",
        quota_limit="sin clave; 429 por IP (throttling): se honra Retry-After, máx. 2 reintentos",
        cadence_ttl="seguidas 2 h y macro 6 h a goteo (sin barrido de universo: 429 casi siempre); cache entre tenants",
        fallback="Yahoo Finance RSS + Google News RSS (carril por ticker: GDELT "
        "devuelve 429 en la mayoría de las consultas)",
        fallback_automatic=True,
        if_down="429 tipado (GdeltRateLimited) con ventana; el carril por ticker sigue con RSS",
        stale_policy=STALE_NOTICIAS,
        source="app/services/connectors/gdelt.py",
        health_key="gdelt",
    ),
    ProviderCard(
        key="news_rag", name="RAG de noticias (Qdrant news_rag_v1)",
        area="noticias", provides="Búsqueda semántica sobre noticias con decay temporal",
        quota_limit="sin límite (almacén propio)",
        cadence_ttl="TTL 90 días, half-life 30 días; ingesta solo por actor RSS 15 min",
        fallback="ninguno",
        if_down="APAGADO por defecto (NEWS_RAG_ENABLED=false): sin corpus ingerido; la búsqueda no responde",
        stale_policy=STALE_NOTICIAS,
        source="app/services/news_rag.py",
        health_key="qdrant",  # el almacén es Qdrant (clave qdrant)
    ),
    # -------------------------------------------------------------- filings
    ProviderCard(
        key="sec_edgar", name="SEC EDGAR",
        area="filings", provides="Filings, hechos XBRL y ownership (EDGAR)",
        quota_limit="10 req/s; User-Agent con contacto (política publicada de la SEC)",
        cadence_ttl="refresco SEC cada 4 h (sec_refresh, cron hour=*/4); "
        "backfill de fundamentales diario 03:40",
        fallback="hf_snapshot (mirror en 401/403)",
        fallback_automatic=True,
        if_down="mirror HF o sin hechos nuevos, con registro del fallo",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/sec_edgar.py",
        health_key="sec_edgar",
    ),
    ProviderCard(
        key="esef", name="ESEF (filings.xbrl.org)",
        area="filings", provides="Paquetes ESEF europeos (XBRL)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="ingesta periódica; documentos 30 d en el panel",
        fallback="esef_snapshot (ingesta desde snapshot local)",
        fallback_automatic=True,
        if_down="ingesta desde snapshot local o sin documentos nuevos",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/esef.py",
        health_key="esef",
    ),
    ProviderCard(
        key="cnmv", name="CNMV",
        area="filings", provides="Hechos relevantes y cortos (España)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="NOD/PS diaria; OIR cada 30 min tras flag CNMV_OIR_INGESTION_ENABLED (ingest_cnmv_oir)",
        fallback="ninguno", if_down="sin hechos nuevos, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/cnmv.py",
        health_key="cnmv",
    ),
    ProviderCard(
        key="esma_firds", name="ESMA FIRDS",
        area="filings", provides="Identidad ISIN/MIC/venue/LEI de listados UE (testigo, tras flag)",
        quota_limit="sin clave, sin límite publicado; reproducción con atribución a ESMA",
        cadence_ttl="full semanal + delta diario a caché local; apagado por defecto (GERARAI_ESMA_FIRDS_ENABLED)",
        fallback="ninguno", if_down="flag apagado o sin testigo, error explícito (fail-closed); el mapa no se corrige en silencio",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/esma_firds.py",
        health_key="esma_firds",
    ),
    ProviderCard(
        key="fr_inpi", name="DGE (RNCS / INPI, Francia)",
        area="filings", provides="Ingresos y resultado neto de cuentas consolidadas públicas por SIREN, en EUR",
        quota_limit="sin clave; X-RateLimit-Limit observado: 50.000/día, no garantizado",
        cadence_ttl="solo CLI, GERARAI_FR_INPI_ENABLED apagado por defecto; caché 6 h (vacíos 15 min)",
        fallback="ninguno", if_down="distingue no_data, rate_limited, unavailable e invalid_data",
        stale_policy="sin cadencia garantizada; cierre, modificación del conjunto y consulta separados",
        source="app/services/connectors/fr_inpi.py",
        health_key=None,  # sin sondeo ni tráfico de fondo
    ),
    ProviderCard(
        key="fca_nsm", name="FCA National Storage Mechanism",
        area="filings", provides="Documentos regulados (Reino Unido)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="ingesta periódica",
        fallback="ninguno", if_down="sin documentos nuevos, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/fca_nsm.py",
        health_key="fca_nsm",
    ),
    ProviderCard(
        key="gleif", name="GLEIF (registro LEI)",
        area="filings", provides="Identidad LEI/nombre legal por ISIN o nombre (testigo ESEF)",
        quota_limit="sin clave, 60 req/min por usuario; datos CC0 1.0",
        cadence_ttl="lectura en vivo bajo demanda en la resolucion de emisor ESEF",
        fallback="ninguno", if_down="sin testigo LEI, error explicito (fail-closed); no se inventa identidad",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/esef.py",
        health_key=None,
    ),
    ProviderCard(
        key="companies_house", name="Companies House (UK)",
        area="filings", provides="Filings de empresas británicas",
        quota_limit="clave API propia; 600 peticiones/5 min por clave (guias del desarrollador)",
        cadence_ttl="ingesta periódica",
        fallback="ninguno", if_down="sin filings nuevos, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/companies_house.py",
        health_key="companies_house",
    ),
    ProviderCard(
        key="house_ptr", name="US House PTR (disclosures-clerk)",
        area="filings", provides="Operaciones de congresistas (disclosure)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="refresco cada 6 h (house_ptr)",
        fallback="ninguno", if_down="sin disclosures nuevas, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/house_ptr.py",
        health_key="house_ptr",
    ),
    ProviderCard(
        key="form13f_dataset", name="SEC 13F bulk dataset",
        area="filings", provides="Posiciones 13F en bloque (dataset SEC)",
        quota_limit="sin clave (dataset público); sin límite publicado",
        cadence_ttl="publicación trimestral del dataset; ingesta periódica",
        fallback="ninguno", if_down="sin dataset nuevo, con registro del fallo",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/form13f_dataset.py",
        health_key="form13f_dataset",
    ),
    ProviderCard(
        key="form_nport_dataset", name="SEC N-PORT bulk dataset",
        area="filings", provides="Carteras de fondos N-PORT en bloque",
        quota_limit="sin clave (dataset público); sin límite publicado",
        cadence_ttl="publicación trimestral del dataset; ingesta periódica",
        fallback="ninguno", if_down="sin dataset nuevo, con registro del fallo",
        stale_policy=STALE_FUNDAMENTALES,
        source="app/services/connectors/form_nport_dataset.py",
        health_key="form_nport_dataset",
    ),
    ProviderCard(
        key="ir", name="Páginas de relación con inversores (IR)",
        area="filings", provides="Comunicados y presentaciones de emisores (páginas IR y RSS)",
        quota_limit="sin clave; términos de cada emisor",
        cadence_ttl="refresco IR 1 h (ir_refresh)",
        fallback="ninguno", if_down="sin comunicados nuevos, con registro del fallo",
        stale_policy=STALE_NOTICIAS,
        source="app/services/connectors/ir.py",
        health_key="ir",
    ),
    ProviderCard(
        key="amf_vad", name="AMF (ventas en corto, Francia)",
        area="filings", provides="Ventas en corto declaradas (AMF)",
        quota_limit="sin clave, sin límite publicado; reutilización no comercial",
        cadence_ttl="ingesta periódica",
        fallback="ninguno", if_down="sin datos nuevos, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/amf_vad.py",
        health_key="amf_vad",
    ),
    ProviderCard(
        key="tracefour", name="Tracefour (PDMR UK)",
        area="filings", provides="Operaciones de directivos (PDMR, Reino Unido)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="ingesta periódica",
        fallback="ninguno", if_down="sin operaciones nuevas, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/uk_pdmr_tracefour.py",
        health_key="tracefour",
    ),
    ProviderCard(
        key="subtel", name="SUBTEL Chile (registro de decretos)",
        area="filings", provides="Decretos de telecomunicaciones (Chile)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="refresco diario (subtel_decrees_refresh, 24 h)",
        fallback="ninguno", if_down="sin decretos nuevos, con registro del fallo",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/subtel.py",
        health_key="subtel",
    ),
    ProviderCard(
        key="nasdaq", name="Nasdaq (calendario API)",
        area="filings", provides="Calendario de resultados (api.nasdaq.com)",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="lectura bajo demanda",
        fallback="ninguno", if_down="sin calendario, con aviso",
        stale_policy=STALE_NOTICIAS,
        source="app/services/connectors/earnings_calendar.py",
        health_key="nasdaq",
    ),
    ProviderCard(
        key="finra", name="FINRA",
        area="filings", provides="Volumen corto diario (RegSHO) y posición corta quincenal",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="diario (RegSHO) y quincenal (posición consolidada)",
        fallback="ninguno", if_down="sin datos de cortos, con aviso",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/connectors/short_interest.py",
        health_key="finra",
    ),
)
# fmt: on

# fmt: off
PROVIDER_INVENTORY += (
    # --------------------------------------------------------------- cripto
    ProviderCard(
        key="kraken_market", name="Kraken (spot cripto)",
        area="cripto", provides="Precio y volumen spot (8 monedas) + ticker en vivo",
        quota_limit="sin clave (API pública), sin límite publicado",
        cadence_ttl="escáner 60 min; ticker en vivo por tick de paper trading",
        fallback="Coinbase como contraste (no como sustituto del fill)",
        if_down="si el ticker falla no se abre ni se cierra nada ese tick (nunca "
        "precio rancio o inventado); el resumen lo declara (precio_fuente=sin_precio_vivo)",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/cripto_spot.py",
        health_key="kraken_market",
    ),
    ProviderCard(
        key="coinbase_market", name="Coinbase Exchange (spot cripto)",
        area="cripto", provides="Precio spot de contraste (8 monedas)",
        quota_limit="sin clave (API pública), sin límite publicado",
        cadence_ttl="contraste por tick del escáner (60 min)",
        fallback="ninguno",
        if_down="fila sin precio de contraste; status partial con aviso que nombra las monedas",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/cripto_spot.py",
        health_key="coinbase_market",
    ),
    ProviderCard(
        key="okx_derivados", name="OKX (derivados cripto)",
        area="cripto", provides="Funding y open interest de perpetuos",
        quota_limit="sin clave (API pública), sin límite publicado",
        cadence_ttl="por tick del escáner (60 min)",
        fallback="ninguno", if_down="sin funding/OI ese tick; la señal no se inventa",
        stale_policy=STALE_PRECIOS,
        source="app/services/connectors/cripto_derivados.py",
        health_key="okx_derivados",
    ),
    ProviderCard(
        key="fng_alternative", name="Fear & Greed Index (alternative.me)",
        area="cripto", provides="Índice de miedo/codicia cripto",
        quota_limit="sin clave, sin límite publicado",
        cadence_ttl="publicación diaria; lectura bajo demanda",
        fallback="ninguno", if_down="sin índice, con aviso",
        stale_policy=STALE_NOTICIAS,
        source="app/services/connectors/fng_alternative.py",
        health_key="fng_alternative",
    ),
    # ------------------------------------------------------------------ llm
    ProviderCard(
        key="llm", name="Cadena LLM (OpenCode Go → Groq → Gemini → OpenCode free)",
        area="llm", provides="Respuestas del Cerebro y del chat (modelos de lenguaje)",
        quota_limit="cuotas de la suscripción OpenCode Go + límites de cada backup; sin cifra en el repo",
        cadence_ttl="sin TTL: cada llamada es en vivo; las respuestas de fallback de modelo nunca se cachean",
        fallback="Groq (openai/gpt-oss-120b) → Gemini AI Studio → modelos free "
        "de OpenCode; fallback_trail con el motivo",
        fallback_automatic=True,
        if_down="503 si el primario y los backups fallan; la respuesta por respaldo "
        "se marca («Respondido por respaldo (Groq) porque OpenCode Go falló: <motivo>»)",
        stale_policy="sin dato cacheado: sin marca de antigüedad aplicable",
        source="docs/AI_PROVIDER_STRATEGY.md; app/llm/",
        health_key=None,  # pendiente de alta en data_source_health
    ),
    # -------------------------------------------------------------- almacen
    ProviderCard(
        key="qdrant", name="Qdrant (vector DB)",
        area="almacen", provides="Índices vectoriales RAG (legacy 384, v2 e5-large, news_rag_v1)",
        quota_limit="sin límite (infra propia)",
        cadence_ttl="sin TTL en el índice legacy; news_rag_v1 TTL 90 días",
        fallback="keyword_search (modo lexical_only cuando el vector no responde)",
        fallback_automatic=True,
        if_down="búsqueda universal en lexical_only con vector_status=unavailable:<tipo>; "
        "la frontera unificada marca la pata degradada (UnifiedResult.degraded)",
        stale_policy=STALE_DOCUMENTOS,
        source="app/services/rag.py; app/services/unified_retrieval.py",
        health_key="qdrant",
    ),
    ProviderCard(
        key="redis", name="Redis (caché)",
        area="almacen", provides="Caché y colas (Dramatiq)",
        quota_limit="sin límite (infra propia)",
        cadence_ttl="según clave; sin TTL global declarado",
        fallback="in_memory_lru (declarado, NO automático: sin Redis se ejecuta la función, fail-open)",
        if_down="fail-open: sin Redis la función se ejecuta sin caché (sin LRU en memoria)",
        stale_policy="sin marca de antigüedad: el fallo de caché no se distingue en la respuesta",
        source="app/services/data_source_health.py",
        health_key="redis",
    ),
)
# fmt: on


def get_provider(key: str) -> ProviderCard | None:
    """Ficha por clave, o ``None`` si el proveedor no está inventariado."""
    for card in PROVIDER_INVENTORY:
        if card.key == key:
            return card
    return None


def providers_by_area(area: str) -> tuple[ProviderCard, ...]:
    """Fichas de un área (macro | precios | noticias | filings | cripto | llm | almacen)."""
    return tuple(card for card in PROVIDER_INVENTORY if card.area == area)


def providers_without_fallback() -> tuple[ProviderCard, ...]:
    """Fichas sin respaldo declarado: el punto ciego del inventario."""
    return tuple(card for card in PROVIDER_INVENTORY if card.fallback == "ninguno")


def providers_without_health_circuit() -> tuple[ProviderCard, ...]:
    """Fichas sin circuito en el registro de salud (pendientes de alta)."""
    return tuple(card for card in PROVIDER_INVENTORY if card.health_key is None)


def validate_inventory() -> list[str]:
    """Problemas del inventario (vacío = válido).

    No importa código de la app: la unión con el registro de salud en
    vivo se pinea en ``tests/test_provider_inventory.py``.
    """
    problems: list[str] = []
    seen: set[str] = set()
    required = ("name", "area", "provides", "quota_limit", "cadence_ttl",
                "fallback", "if_down", "stale_policy", "source")
    for card in PROVIDER_INVENTORY:
        if card.key in seen:
            problems.append(f"clave duplicada: {card.key}")
        seen.add(card.key)
        for field_name in required:
            if not getattr(card, field_name):
                problems.append(f"{card.key}: campo vacío: {field_name}")
        if card.fallback_automatic and card.fallback == "ninguno":
            problems.append(f"{card.key}: fallback_automatic sin fallback declarado")
    return problems
