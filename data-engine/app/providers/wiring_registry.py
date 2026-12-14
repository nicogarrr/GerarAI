"""Registro único de cableado productor -> consumidores (anti-silos).

Orden de Nicolás 2026-12-12 18:31 CET: «Revisa en todas partes que todo
este cableado». Hoy se verificó que lo nuevo no nacía cableado al Cerebro
(ver docs/CABLEADO.md). Este registro es la fuente única que declara, por
productor (proveedor externo o módulo interno): dónde guarda, qué
consumidores de superficie lo leen CON EVIDENCIA en código (archivo +
símbolo que debe existir en ese archivo), flag, licencia y estado.

Reglas que hace cumplir tests/test_wiring_registry.py en CI:

- Todo proveedor de PROVIDER_INVENTORY tiene exactamente una entrada aquí
  y ninguna entrada de tipo proveedor sobra (alta obligatoria).
- Un consumidor declarado sin evidencia real en código (archivo ausente o
  símbolo ausente = vía muerta) rompe CI.
- Un flag declarado que no aparece en data-engine/app rompe CI.
- Todo productor que no esté "cableado" figura en KNOWN_GAPS con motivo;
  la lista es exacta y decreciente: al cablear un hueco hay que retirarlo
  de KNOWN_GAPS o CI falla. Nada de silencio.
- "desconocido"/"desconocida" es un valor explícito válido; inventar una
  celda no lo es. La evidencia es a nivel de import/referencia en código,
  no prueba de recorrido UX extremo a extremo.

Alta de un frente nuevo: ver docs/CABLEADO.md (checklist obligatorio).
"""

from __future__ import annotations

from dataclasses import dataclass

#: Consumidores de superficie reconocidos (+ ingesta/api/salud, que por sí
#: solos NO cuentan como cableado: prueban tubería, no superficie).
CONSUMIDORES = frozenset({
    "valoracion", "tesis", "cerebro", "alertas", "screener", "cartera",
    "fiscalidad", "pdf", "expertos", "busqueda", "notificaciones",
    "ingesta", "api", "salud",
})
SUPERFICIE = frozenset({
    "valoracion", "tesis", "cerebro", "alertas", "screener", "cartera",
    "fiscalidad", "pdf", "expertos", "busqueda", "notificaciones",
})
ESTADOS = frozenset({"cableado", "parcial", "sin_consumidor", "desconocido"})


@dataclass(frozen=True)
class Consumidor:
    """Consumidor declarado con evidencia comprobable en código."""

    nombre: str  # uno de CONSUMIDORES
    evidencia_archivo: str  # ruta desde la raíz del repo
    evidencia_simbolo: str  # texto que debe aparecer en ese archivo


@dataclass(frozen=True)
class Productor:
    """Ficha de cableado de un productor."""

    key: str
    tipo: str  # "proveedor" (en PROVIDER_INVENTORY) | "modulo"
    fuente: str  # módulo/ruta que produce el dato
    consumidores: tuple[Consumidor, ...]
    flag: str | None  # env que lo apaga/enciende; None = sin flag conocido
    licencia: str  # o "desconocida" explícito
    almacen: str  # dónde guarda; o "desconocido" explícito
    estado: str  # uno de ESTADOS
    nota: str = ""


def _c(nombre: str, archivo: str, simbolo: str) -> Consumidor:
    return Consumidor(nombre, archivo, simbolo)


# fmt: off
WIRING: tuple[Productor, ...] = (
    Productor('nyfed', 'proveedor', 'app/services/connectors/nyfed_sofr.py', (_c('cerebro', 'data-engine/app/services/sofr_iorb_service.py', 'nyfed_sofr'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('fed_iorb', 'proveedor', 'app/services/connectors/fed_iorb.py', (_c('cerebro', 'data-engine/app/services/sofr_iorb_service.py', 'fed_iorb'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('fed_h41', 'proveedor', 'app/services/connectors/fed_h41.py', (_c('cerebro', 'data-engine/app/services/fed_liquidity_service.py', 'fed_h41'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('treasury', 'proveedor', 'app/services/connectors/treasury_csv.py', (_c('cerebro', 'data-engine/app/services/treasury_macro_service.py', 'treasury_csv'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('treasury_auctions', 'proveedor', 'app/services/connectors/treasurydirect_auctions.py', (_c('cerebro', 'data-engine/app/services/treasury_auctions_service.py', 'treasurydirect_auctions'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('ecb', 'proveedor', 'app/services/connectors/ecb.py', (_c('cerebro', 'data-engine/app/services/brain_fx_tools.py', 'ecb'), _c('ingesta', 'data-engine/app/services/market_refresh_service.py', 'ecb'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('ecb_data', 'proveedor', 'app/services/connectors/ecb_data.py', (_c('cerebro', 'data-engine/app/services/brain_euribor_tool.py', 'ecb_data'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('bde', 'proveedor', 'app/services/connectors/bde.py', (_c('cerebro', 'data-engine/app/services/bde_macro_service.py', 'bde'),), 'GERARAI_BDE_MACRO_ENABLED', 'CC BY 4.0 por conjunto citando la fuente (ficha en registry.py)', 'desconocido', 'parcial', 'En main tras flag apagado; fila macro Cerebro; falta deploy+flag y health_key (INFORME 2026-12-12).'),
    Productor('eurostat', 'proveedor', 'app/services/connectors/eurostat.py', (_c('cerebro', 'data-engine/app/services/eurostat_macro_service.py', 'eurostat'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('ine', 'proveedor', 'app/services/connectors/ine.py', (), 'GERARAI_INE_MACRO_ENABLED', 'CC BY 4.0 citando al INE (ficha en registry.py)', 'desconocido', 'sin_consumidor', 'Conector tras flag sin servicio consumidor en main; cableado en PR #8365 (abierta).'),
    Productor('bls', 'proveedor', 'app/services/connectors/bls.py', (_c('cerebro', 'data-engine/app/services/bls_cpi_effects_service.py', 'bls'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('bea', 'proveedor', 'app/services/connectors/bea_nipa.py', (_c('cerebro', 'data-engine/app/services/bea_macro_service.py', 'bea_nipa'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('census', 'proveedor', 'app/services/connectors/census_acs.py', (_c('cerebro', 'data-engine/app/services/census_macro_service.py', 'census_acs'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('cot_cftc', 'proveedor', 'app/services/connectors/cot_cftc.py', (_c('cerebro', 'data-engine/app/services/cot_macro_service.py', 'cot_cftc'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('oecd', 'proveedor', 'app/services/connectors/oecd_sdmx.py', (_c('cerebro', 'data-engine/app/services/oecd_macro_service.py', 'oecd_sdmx'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('worldbank', 'proveedor', 'app/services/connectors/worldbank.py', (_c('cerebro', 'data-engine/app/services/worldbank_macro_service.py', 'worldbank'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('bis', 'proveedor', 'app/services/connectors/bis_sdmx.py', (_c('cerebro', 'data-engine/app/services/bis_macro_service.py', 'bis_sdmx'),), None, 'uso sin restriccion citando al BIS, sin cargo adicional (data.bis.org/help/legal)', 'desconocido', 'cableado', 'Panel Mercados tras FREE_SOURCES_BIS_POLICY_RATES_ENABLED (frontend, apagado); Cerebro en vivo con cita.'),
    Productor('boe', 'proveedor', 'app/services/connectors/boe_iadb.py', (_c('cerebro', 'data-engine/app/services/boe_macro_service.py', 'boe_iadb'),), None, 'OGL v3.0 citando la fuente; sin series de terceros ni SONIA (ficha en macro_source_registry.py)', 'desconocido', 'cableado', 'P11: Bank Rate IUDBEDR en vivo para el Cerebro, pregunta directa; sin panel ni panorama.'),
    Productor('bundesbank', 'proveedor', 'app/services/connectors/bundesbank_sdmx.py', (_c('cerebro', 'data-engine/app/services/bundesbank_macro_service.py', 'bundesbank_sdmx'),), None, 'reuso ESCB citando la fuente sin modificar; datos de terceros fuera (ficha en macro_source_registry.py)', 'desconocido', 'cableado', 'P11: Bund 10a BBSIS en vivo para el Cerebro, pregunta directa; IPC Destatis fuera por derechos.'),
    Productor('dbnomics', 'proveedor', 'app/services/connectors/dbnomics.py', (_c('cerebro', 'data-engine/app/services/dbnomics_macro_service.py', 'dbnomics'),), None, 'terminos del FMI: cita obligatoria, comercial con permiso previo', 'desconocido', 'cableado', 'Solo serie verificada FMI WEO GGXWDG_NGDP ESP/DEU; panel tras FREE_SOURCES_DBNOMICS_IMF_ENABLED (frontend, apagado).'),
    Productor('fred', 'proveedor', 'app/services/connectors/fred.py', (_c('ingesta', 'data-engine/app/services/financial_ingestion_service.py', 'fred'), _c('valoracion', 'data-engine/app/services/wacc_input_service.py', 'fred'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('fomc_calendar', 'proveedor', 'app/services/connectors/macro_calendar.py', (_c('cerebro', 'data-engine/app/services/macro_calendar_service.py', 'macro_calendar'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('bls_calendar', 'proveedor', 'app/services/connectors/macro_calendar.py', (_c('cerebro', 'data-engine/app/services/macro_calendar_service.py', 'macro_calendar'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('official_fx', 'proveedor', 'app/services/connectors/official_fx.py', (_c('ingesta', 'data-engine/app/services/fx_backfill.py', 'official_fx'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('yahoo_finance', 'proveedor', 'app/services/connectors/yahoo.py', (_c('cerebro', 'data-engine/app/services/brain_commodities_tool.py', 'yahoo'), _c('ingesta', 'data-engine/app/services/company_resolver.py', 'yahoo'), _c('api', 'data-engine/app/api/routes/market.py', 'yahoo'),), None, 'sin API oficial; términos prohíben scraping sin permiso (ficha en registry.py)', 'desconocido', 'cableado', ''),
    Productor('twelvedata', 'proveedor', 'app/services/twelvedata_fx_ingest.py', (_c('ingesta', 'data-engine/app/workers/dramatiq_app.py', 'twelvedata_fx_ingest'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('finnhub', 'proveedor', 'app/services/connectors/finnhub.py', (_c('ingesta', 'data-engine/app/services/company_events_service.py', 'finnhub'), _c('tesis', 'data-engine/app/services/thesis_evidence_service.py', 'finnhub'), _c('valoracion', 'data-engine/app/services/valuation_metrics_service.py', 'finnhub'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('fmp', 'proveedor', 'app/services/connectors/fmp.py', (_c('ingesta', 'data-engine/app/services/financial_ingestion_service.py', 'fmp'), _c('api', 'data-engine/app/api/routes/companies.py', 'fmp'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('alpha_vantage', 'proveedor', 'app/services/connectors/alpha_vantage.py', (), None, 'desconocida', 'desconocido', 'sin_consumidor', 'Respaldo declarado de Yahoo sin consumidores (ficha registry.py); solo lo importa la ruta de salud.'),
    Productor('marketstack', 'proveedor', 'docs/ROTACION_CLAVES.md (sin código en app/)', (), None, 'desconocida', 'desconocido', 'sin_consumidor', 'Sin código en app/: solo clave histórica en docs/ROTACION_CLAVES.md (ficha registry.py).'),
    Productor('stooq', 'proveedor', 'app/services/connectors/stooq.py', (), None, 'prohíbe redistribuir sin consentimiento (ficha en registry.py)', 'desconocido', 'sin_consumidor', 'Ficha no mostrable por licencia; ningún importador fuera de connectors/ en el SHA auditado.'),
    Productor('damodaran', 'proveedor', 'app/services/connectors/damodaran.py', (_c('valoracion', 'data-engine/app/services/wacc_input_service.py', 'damodaran'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('openfigi', 'proveedor', 'app/services/connectors/openfigi.py', (_c('ingesta', 'data-engine/scripts/sync_instruments.py', 'enrich_figi_openfigi'),), None, 'Dominio público solo para identificadores FIGI: https://www.openfigi.com/docs/terms-of-service', 'instrument_references (SQL, enriquecimiento manual)', 'parcial', 'CLI opcional --enrich-openfigi; el refresco semanal no llama a OpenFIGI y el resolver no consulta la API.'),
    Productor('rss', 'proveedor', 'app/services/connectors/rss.py', (), None, 'desconocida', 'news_events (SQL) según INFORME 2026-12-12', 'parcial', 'Ingesta a news_events verificada en INFORME; importador directo fuera de connectors/ no localizado por grep de imports.'),
    Productor('gdelt', 'proveedor', 'app/services/connectors/gdelt.py', (_c('cerebro', 'data-engine/app/services/brain_live_tools.py', 'gdelt'), _c('ingesta', 'data-engine/app/workers/dramatiq_app.py', 'gdelt'),), None, 'desconocida', 'news_events (SQL) / lectura en vivo según INFORME 2026-12-12', 'cableado', ''),
    Productor('news_rag', 'proveedor', 'app/services/news_rag.py', (_c('busqueda', 'data-engine/app/services/graph_retrieval_service.py', 'news_rag'), _c('valoracion', 'data-engine/app/services/news_valuation.py', 'news_rag'), _c('ingesta', 'data-engine/app/workers/dramatiq_app.py', 'news_rag'),), 'NEWS_RAG_ENABLED', 'desconocida', 'Qdrant news_rag_v1 (apagado; colección inexistente según INFORME 2026-12-12)', 'parcial', 'Apagado por defecto (NEWS_RAG_ENABLED); no alimenta al chat (INFORME 2026-12-12).'),
    Productor('sec_edgar', 'proveedor', 'app/services/connectors/sec_edgar.py', (_c('ingesta', 'data-engine/app/services/annual_report_exhibits.py', 'sec_edgar'), _c('tesis', 'data-engine/app/services/thesis_evidence_service.py', 'sec_edgar'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('esef', 'proveedor', 'app/services/connectors/esef.py', (_c('ingesta', 'data-engine/app/services/esef_live.py', 'esef'),), None, 'sin terminos de reuso publicados en filings.xbrl.org: catalogado sin servir hasta cerrar derechos (P11)', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('cnmv', 'proveedor', 'app/services/connectors/cnmv.py', (_c('ingesta', 'data-engine/app/services/cnmv_oir_ingestion.py', 'cnmv'),), 'CNMV_OIR_INGESTION_ENABLED', 'desconocida', 'desconocido', 'parcial', 'OIR tras flag CNMV_OIR_INGESTION_ENABLED; private_use, nunca corpus compartido (INFORME 2026-12-12).'),
    Productor('esma_firds', 'proveedor', 'app/services/connectors/esma_firds.py', (_c('ingesta', 'data-engine/app/services/firds_identity_witness.py', 'esma_firds'),), 'GERARAI_ESMA_FIRDS_ENABLED', 'reproducción con atribución a ESMA (ficha en registry.py)', 'desconocido', 'parcial', 'Testigo ISIN/MIC tras flag apagado; falta job+superficie; no debe ir al RAG (INFORME 2026-12-12).'),
    Productor('fr_inpi', 'proveedor', 'app/services/connectors/fr_inpi.py', (_c('ingesta', 'data-engine/app/services/fr_inpi_evidence.py', 'InpiClient'),), 'GERARAI_FR_INPI_ENABLED', 'Etalab 2.0: atribuir fuente y fecha de actualización', 'memoria local sin persistencia', 'parcial', 'Solo CLI por SIREN; sin promoción a valoración, RAG ni UI.'),
    Productor('fca_nsm', 'proveedor', 'app/services/connectors/fca_nsm.py', (_c('ingesta', 'data-engine/app/services/esef_live.py', 'fca_nsm'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('gleif', 'proveedor', 'app/services/connectors/esef.py', (_c('ingesta', 'data-engine/app/services/esef_live.py', 'gleif_lei_records'),), None, 'CC0 1.0: reuso libre sin atribucion; sin sugerir respaldo (ficha en macro_source_registry.py)', 'desconocido', 'parcial', 'P11: testigo LEI dentro del conector ESEF; falta circuito de salud propio y superficie de identidad.'),
    Productor('companies_house', 'proveedor', 'app/services/connectors/companies_house.py', (_c('ingesta', 'data-engine/app/services/companies_house_evidence.py', 'companies_house'),), None, 'registro publico sin reglas de uso impuestas (s.47 CDPA 1988); OGL v3.0 solo para material propio de Companies House; datos personales con RGPD propio', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('house_ptr', 'proveedor', 'app/services/connectors/house_ptr.py', (_c('ingesta', 'data-engine/app/services/politician_trades.py', 'house_ptr'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('form13f_dataset', 'proveedor', 'app/services/connectors/form13f_dataset.py', (_c('ingesta', 'data-engine/app/services/institutional_activity.py', 'form13f_dataset'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('form_nport_dataset', 'proveedor', 'app/services/connectors/form_nport_dataset.py', (_c('ingesta', 'data-engine/app/services/fund_holders.py', 'form_nport_dataset'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('ir', 'proveedor', 'app/services/connectors/ir.py', (_c('tesis', 'data-engine/app/services/thesis_evidence_service.py', 'ir'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('amf_vad', 'proveedor', 'app/services/connectors/amf_vad.py', (_c('ingesta', 'data-engine/app/services/short_positions_service.py', 'amf_vad'),), None, 'reutilización no comercial (ficha en registry.py)', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('tracefour', 'proveedor', 'app/services/connectors/uk_pdmr_tracefour.py', (_c('ingesta', 'data-engine/app/services/uk_pdmr_ingestion.py', 'uk_pdmr_tracefour'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('subtel', 'proveedor', 'app/services/connectors/subtel.py', (_c('ingesta', 'data-engine/app/workers/dramatiq_app.py', 'subtel'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('nasdaq', 'proveedor', 'app/services/connectors/earnings_calendar.py', (_c('cerebro', 'data-engine/app/services/brain_dividends_tool.py', 'earnings_calendar'), _c('ingesta', 'data-engine/app/services/earnings_dates_service.py', 'earnings_calendar'), _c('tesis', 'data-engine/app/services/thesis_evidence_service.py', 'earnings_calendar'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('finra', 'proveedor', 'app/services/connectors/short_interest.py', (_c('ingesta', 'data-engine/app/services/short_positions_service.py', 'short_interest'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('kraken_market', 'proveedor', 'app/services/connectors/cripto_spot.py', (_c('ingesta', 'data-engine/app/services/cripto_activacion_service.py', 'cripto_spot'), _c('screener', 'data-engine/app/services/cripto_scanner.py', 'cripto_spot'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('coinbase_market', 'proveedor', 'app/services/connectors/cripto_spot.py', (_c('ingesta', 'data-engine/app/services/cripto_activacion_service.py', 'cripto_spot'), _c('screener', 'data-engine/app/services/cripto_scanner.py', 'cripto_spot'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('okx_derivados', 'proveedor', 'app/services/connectors/cripto_derivados.py', (_c('ingesta', 'data-engine/app/models/__init__.py', 'cripto_derivados'), _c('screener', 'data-engine/app/services/cripto_scanner.py', 'cripto_derivados'),), None, 'desconocida', 'desconocido', 'cableado', ''),
    Productor('fng_alternative', 'proveedor', 'app/services/connectors/fng_alternative.py', (_c('ingesta', 'data-engine/app/services/cripto_sentiment_service.py', 'fng_alternative'),), None, 'desconocida', 'desconocido', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('llm', 'proveedor', 'docs/AI_PROVIDER_STRATEGY.md', (), None, 'desconocida', 'desconocido', 'parcial', 'Cadena LLM del Cerebro (docs/AI_PROVIDER_STRATEGY.md); sin health_key y cuota agotada hasta 2026-12-14 01:00.'),
    Productor('qdrant', 'proveedor', 'app/services/rag.py', (_c('cerebro', 'data-engine/app/services/chat_service.py', 'rag'), _c('ingesta', 'data-engine/app/services/document_ingestion_service.py', 'rag'), _c('tesis', 'data-engine/app/services/thesis_context.py', 'rag'),), None, 'desconocida', 'Qdrant (legacy 384, v2 e5-large, news_rag_v1)', 'cableado', ''),
    Productor('redis', 'proveedor', 'app/services/data_source_health.py', (_c('ingesta', 'data-engine/app/services/fund_holders.py', 'data_source_health'), _c('salud', 'data-engine/app/services/source_health_watchdog.py', 'data_source_health'), _c('api', 'data-engine/app/api/routes/health.py', 'data_source_health'),), None, 'desconocida', 'Redis (caché y colas Dramatiq)', 'parcial', 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.'),
    Productor('tesis_viva', 'modulo', 'data-engine/app/services/thesis_change_types.py', (_c('tesis', 'data-engine/app/services/thesis_change_identity.py', 'thesis_change'),), None, 'propia (datos del usuario)', 'desconocido', 'parcial', 'Tesis publicada sí entra al Cerebro; avisos de cambio y decisiones no los leía el chat: PR #8375 abierta (INFORME 2026-12-12).'),
    Productor('moat', 'modulo', 'data-engine/app/services/moat_subtype_taxonomy.py', (), None, 'propia', 'desconocido', 'parcial', 'Sin cablear al Cerebro en main; contexto+tool experto en PR #8374 abierta (INFORME 2026-12-12).'),
    Productor('doctrina_propia', 'modulo', 'data-engine/evals/rag/official_sources_v1.json', (), None, 'propia sin registrar: el manifiesto exige fuente https/derechos (decisión de autoría pendiente)', 'Qdrant knowledge v2 (sin registrar)', 'parcial', 'Textos opciones/moat/merger-arb en PR #8377 abierta; no registrada en manifiesto oficial (INFORME 2026-12-12).'),
    Productor('renta_irpf', 'modulo', 'data-engine/app/services/brain_taxes_tool.py', (_c('cerebro', 'data-engine/app/services/brain_taxes_tool.py', 'renta/irpf'), _c('fiscalidad', 'data-engine/app/services/brain_taxes_tool.py', '/taxes'),), None, 'propia (datos del usuario)', 'informe de renta guardado', 'parcial', 'Tool sobre informe guardado sí; PDF/calendario/casillas no entran solos al Cerebro (INFORME 2026-12-12).'),
    Productor('importadores_broker', 'modulo', 'data-engine/app/services/broker_import/spanish_banks.py', (_c('cartera', 'data-engine/app/services/broker_import/__init__.py', 'broker_import'),), None, 'propia (extractos del usuario)', 'cartera/ledger', 'parcial', 'Condicional vía cartera/ledger; imagen de captura jamás al corpus (INFORME 2026-12-12).'),
    Productor('opciones_educativo', 'modulo', 'data-engine/app/services/options_chat.py', (_c('cerebro', 'data-engine/app/services/brain_context_tools.py', 'options_chat'),), None, 'desconocida', 'desconocido', 'parcial', 'Lo viejo sí vía tool options_chat; frente de hoy sin PR al verificar (INFORME 2026-12-12).'),
    Productor('public_deals', 'modulo', 'data-engine/app/services/public_deals.py', (_c('cerebro', 'data-engine/app/services/brain_public_deals_tool.py', 'list_deals'), _c('api', 'data-engine/app/api/routes/public_deals.py', 'public_deals'),), 'PUBLIC_DEALS_ENABLED', 'EDGAR/SEC (ficha en registry.py)', 'public_deals', 'parcial', 'Ingesta+API+UI+tool Cerebro tras flag apagado PUBLIC_DEALS_ENABLED (A24-8); falta encenderlo y alertas de deal en cartera/seguimiento.'),
    Productor('knowledge_v2', 'modulo', 'data-engine/app/services/knowledge_rag/retrieval.py', (_c('cerebro', 'data-engine/app/services/knowledge_chat.py', 'knowledge'),), None, 'manifiesto oficial_sources_v1.json (derechos por fuente)', 'Qdrant v2 e5-large', 'parcial', 'Solo doctrina evergreen; Biblioteca legacy y filings fuera de v2; tesis sin backfill (INFORME 2026-12-12).'),
    Productor('cnmv_ps', 'modulo', 'data-engine/app/services/cnmv_ps_ingestion.py', (_c('tesis', 'data-engine/app/services/ticker_ownership_signals.py', 'cnmv_ps_positions'), _c('cerebro', 'data-engine/app/services/brain_13dg144_tool.py', 'cnmv_ps_positions'),), 'CNMV_PS_SURFACE_ENABLED', 'registro oficial CNMV (ficha en registry.py)', 'schedule_13dg_filings form=PS-ES', 'parcial', 'Ingerido a diario; lector tesis/Cerebro tras flag apagado CNMV_PS_SURFACE_ENABLED (A24-8); falta ficha UI y alerta por umbral.'),
    Productor('edgartools_markdown', 'modulo', 'data-engine/app/services/connectors/edgartools_markdown.py', (), None, 'desconocida', 'sin almacen (no conectado a document_ingestion_service)', 'sin_consumidor', '0 importadores en app/ (solo tests); cablear tras flag o retirar (A24-8, ver DEAD_CONNECTORS).'),
    Productor('expertos', 'modulo', 'data-engine/app/services/expert_team/__init__.py', (_c('expertos', 'data-engine/app/core/config.py', 'EXPERT_TEAM_ENABLED'),), 'EXPERT_TEAM_ENABLED', 'propia', 'borrador de tesis (persistido)', 'parcial', 'Flag=1 pero 0 corridas históricas; ejecución en vivo pendiente de cuota (2026-12-14 01:00).'),
)
# fmt: on

#: Huecos conocidos, EXACTOS y decrecientes: todo productor no "cableado"
#: está aquí con su motivo; cablearlo obliga a retirarlo de esta lista.
KNOWN_GAPS: dict[str, str] = {
    'alpha_vantage': 'Respaldo declarado de Yahoo sin consumidores (ficha registry.py); solo lo importa la ruta de salud.',
    'amf_vad': 'Cerebro/UI bajo demanda + alerta shorts_rising al refrescar; job diario cartera+seguimiento tras flag apagado SHORTS_WATCHLIST_REFRESH_ENABLED (A24-8); falta columna screener.',
    'bde': 'En main tras flag apagado; fila macro Cerebro; falta deploy+flag y health_key (INFORME 2026-12-12).',
    'cnmv_ps': 'Ingerido a diario; lector tesis/Cerebro tras flag apagado CNMV_PS_SURFACE_ENABLED (A24-8); falta ficha UI y alerta por umbral.',
    'cnmv': 'OIR tras flag CNMV_OIR_INGESTION_ENABLED; private_use, nunca corpus compartido (INFORME 2026-12-12).',
    'companies_house': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'doctrina_propia': 'Textos opciones/moat/merger-arb en PR #8377 abierta; no registrada en manifiesto oficial (INFORME 2026-12-12).',
    'esef': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'esma_firds': 'Testigo ISIN/MIC tras flag apagado; falta job+superficie; no debe ir al RAG (INFORME 2026-12-12).',
    'edgartools_markdown': '0 importadores en app/ (solo tests); cablear tras flag o retirar (A24-8, ver DEAD_CONNECTORS).',
    'expertos': 'Flag=1 pero 0 corridas históricas; ejecución en vivo pendiente de cuota (2026-12-14 01:00).',
    'gleif': 'Testigo LEI dentro del conector ESEF; falta circuito de salud propio y superficie de identidad (P11).',
    'fr_inpi': 'Solo CLI, apagado; pendientes mapa emisor-SIREN revisado, circuito de salud y superficie de contraste.',
    'fca_nsm': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'finra': 'Cerebro/UI bajo demanda + alerta shorts_rising al refrescar; job diario cartera+seguimiento tras flag apagado SHORTS_WATCHLIST_REFRESH_ENABLED (A24-8); falta columna screener.',
    'fmp': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'fng_alternative': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'form13f_dataset': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'form_nport_dataset': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'house_ptr': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'importadores_broker': 'Condicional vía cartera/ledger; imagen de captura jamás al corpus (INFORME 2026-12-12).',
    'ine': 'Conector tras flag sin servicio consumidor en main; cableado en PR #8365 (abierta).',
    'knowledge_v2': 'Solo doctrina evergreen; Biblioteca legacy y filings fuera de v2; tesis sin backfill (INFORME 2026-12-12).',
    'llm': 'Cadena LLM del Cerebro (docs/AI_PROVIDER_STRATEGY.md); sin health_key y cuota agotada hasta 2026-12-14 01:00.',
    'marketstack': 'Sin código en app/: solo clave histórica en docs/ROTACION_CLAVES.md (ficha registry.py).',
    'moat': 'Sin cablear al Cerebro en main; contexto+tool experto en PR #8374 abierta (INFORME 2026-12-12).',
    'news_rag': 'Apagado por defecto (NEWS_RAG_ENABLED); no alimenta al chat (INFORME 2026-12-12).',
    'official_fx': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'opciones_educativo': 'Lo viejo sí vía tool options_chat; frente de hoy sin PR al verificar (INFORME 2026-12-12).',
    'openfigi': 'Enriquecimiento por CLI manual; sin consumidor directo en la app ni refresco OpenFIGI programado.',
    'public_deals': 'Ingesta+API+UI+tool Cerebro tras flag apagado PUBLIC_DEALS_ENABLED (A24-8); falta encenderlo y alertas de deal en cartera/seguimiento.',
    'redis': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'renta_irpf': 'Tool sobre informe guardado sí; PDF/calendario/casillas no entran solos al Cerebro (INFORME 2026-12-12).',
    'rss': 'Ingesta a news_events verificada en INFORME; importador directo fuera de connectors/ no localizado por grep de imports.',
    'stooq': 'Ficha no mostrable por licencia; ningún importador fuera de connectors/ en el SHA auditado.',
    'subtel': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'tesis_viva': 'Tesis publicada sí entra al Cerebro; avisos de cambio y decisiones no los leía el chat: PR #8375 abierta (INFORME 2026-12-12).',
    'tracefour': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
    'twelvedata': 'Solo ingesta/API probada por imports; consumidor de superficie desconocido.',
}


#: Conectores sin ningun importador en ``app/`` (solo tests): muertos
#: declarados, no silos silenciosos. Cablear uno obliga a retirarlo de
#: aqui y de KNOWN_GAPS; borrarlo es decision del dueno (licencia/coste).
#: ``cnmv`` generico NO esta: lo usan OIR y resultados CNMV. Alpha Vantage
#: solo lo importa la ruta de salud (cuota), sin consumidor de datos.
DEAD_CONNECTORS: dict[str, str] = {
    "stooq": "0 importadores en app/; licencia prohibe redistribuir sin consentimiento: fallback yahoo->stooq solo tras flag y decision de Nicolas, o retirar.",
    "edgartools_markdown": "0 importadores en app/; via HTML->markdown no conectada a document_ingestion_service: cablear tras flag o retirar.",
    "alpha_vantage": "Solo cuota en api/routes/health.py; fallback declarado de Yahoo no ejecutado: ejecutar tras flag (cuota 25/dia) o retirar la ficha.",
    "marketstack": "Sin codigo en app/: solo clave historica en docs; retirar ficha/clave o construir conector (decision de Nicolas).",
}


def validate_wiring() -> list[str]:
    """Problemas internos del registro (sin tocar disco ni importar app)."""
    problems: list[str] = []
    seen: set[str] = set()
    for p in WIRING:
        if p.key in seen:
            problems.append(f"clave duplicada: {p.key}")
        seen.add(p.key)
        if p.tipo not in ("proveedor", "modulo"):
            problems.append(f"{p.key}: tipo inválido: {p.tipo}")
        if p.estado not in ESTADOS:
            problems.append(f"{p.key}: estado inválido: {p.estado}")
        if not p.fuente or not p.licencia or not p.almacen:
            problems.append(f"{p.key}: fuente/licencia/almacen vacío (usa desconocido)")
        for c in p.consumidores:
            if c.nombre not in CONSUMIDORES:
                problems.append(f"{p.key}: consumidor no reconocido: {c.nombre}")
            if not c.evidencia_archivo or not c.evidencia_simbolo:
                problems.append(f"{p.key}: consumidor {c.nombre} sin evidencia")
        superficie = any(c.nombre in SUPERFICIE for c in p.consumidores)
        if p.estado == "cableado" and not superficie:
            problems.append(f"{p.key}: cableado sin consumidor de superficie")
        if p.estado == "sin_consumidor" and p.consumidores:
            problems.append(f"{p.key}: sin_consumidor pero declara consumidores")
    no_cableados = {p.key for p in WIRING if p.estado != "cableado"}
    if set(KNOWN_GAPS) != no_cableados:
        problems.append(
            "KNOWN_GAPS no coincide con los no cableados: "
            f"sobran={sorted(set(KNOWN_GAPS) - no_cableados)} "
            f"faltan={sorted(no_cableados - set(KNOWN_GAPS))}"
        )
    for key, motivo in KNOWN_GAPS.items():
        if not motivo.strip():
            problems.append(f"KNOWN_GAPS[{key}] sin motivo")
    return problems
