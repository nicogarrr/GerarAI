import {
  normalizeResearchBody,
  researchIdentityHeaders,
} from '@/lib/auth/research-identity';
import { AppError, ExternalAPIError } from '@/lib/types/errors';
import { researchErrorCode, researchErrorDetail, researchErrorFields } from '@/lib/research/error-detail';
import { researchRetryAfterSeconds } from '@/lib/research/rate-limit';
import { RECOMMENDATIONS_TIMEOUT_MS } from '@/lib/research/recommendations';
import { ALERTS_ENGINE_TIMEOUT_MS } from '@/lib/alerts/inbox';

// Only pending network reads are coalesced, never settled response data.
const pendingReads = new Map<string, Promise<Response>>();

/**
 * Reintento único tras un timeout propio en una lectura: el motor tarda
 * ~10 s en arrancar en frío (observado en prod) y el presupuesto rápido es
 * 8 s, así que la página enseñaba «no ha podido completar la consulta»
 * cuando el dato llegaba ~2 s después. Backoff fijo y segundo intento con
 * presupuesto acotado: peor caso timeoutMs + 1 s + min(timeoutMs, 8 s) por
 * llamada (17 s en las lecturas rápidas de portada/cartera), lejos del
 * presupuesto de página de 60 s.
 */
const TIMEOUT_RETRY_BACKOFF_MS = 1_000;
const TIMEOUT_RETRY_BUDGET_CAP_MS = 8_000;
/**
 * Presupuesto de página en Vercel: el layout de (root) exporta
 * maxDuration=60 y las páginas lo heredan; la configuración de código tiene
 * prioridad sobre vercel.json (docs/chat-timeout-qa.md, con fuente de
 * Vercel). El reintento nunca deja la llamada por encima de ese techo: un
 * caller ya en 60 s (p. ej. market/themes, money-flows) no reintenta.
 */
const PLATFORM_PAGE_BUDGET_MS = 60_000;
/** Por debajo de este presupuesto, un segundo intento no aporta. */
const TIMEOUT_RETRY_MIN_BUDGET_MS = 1_000;

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';

/**
 * Tiempos máximos para que una lectura lenta no deje una página esperando en
 * silencio. 15s cubre operaciones normales; las lecturas de home/portfolio
 * tienen un presupuesto más corto porque son datos de navegación.
 */
export const RESEARCH_TIMEOUTS = {
  GLOBAL_MS: 15_000,
  // 45s LLM + DB/guard/transport. Still below the 60s page budget.
  CHAT_MS: 55_000,
  GET_FAST_MS: 8_000,
  // El escaneo insider descarga hasta 20 Form 4 de EDGAR en secuencia: 8s
  // cortaba la lectura a mitad y la pagina mostraba "motor desconectado".
  // El backend ya degrada por filing, asi que este es el presupuesto real
  // para completar el escaneo, no un timeout infinito.
  INSIDER_SCAN_MS: 30_000,
  // Deep value y su radar no caben en el presupuesto "fast" de 8 s que piden
  // sus actions: el cribado es la consulta del incidente A11 (acotada en SQL
  // desde #7929, pero con techo de sentencia de 60 s en el backend desde
  // #8034) y el radar espera a Yahoo con timeout de 20 s por llamada en el
  // backend. Con 8 s el cliente declaraba error mientras el backend seguia
  // trabajando (no cancela el intento abortado) y la recarga del usuario
  // apilaba una segunda ejecucion encima: el amplificador A11 por la puerta
  // de atras, tras cerrar el reintento automatico en #8048. 30 s, como
  // insider, y sigue sin reintento de timeout (NO_TIMEOUT_RETRY_PATHS).
  DEEP_VALUE_MS: 30_000,
  // Las corridas del screener (POST) tardan 15-36 s. Con 15 s cortaban a media
  // corrida y la pagina mostraba "motor desconectado"; el reintento del usuario
  // lanzaba otra corrida pesada encima y agravaba la concurrencia. 50 s cabe en
  // el presupuesto de pagina de 60 s y un POST nunca se reintenta aqui.
  SCREENER_RUN_MS: 50_000,
  // La corrida del embudo ProPicks (POST /api/propicks/runs) tardaba ~43 s
  // en A11 y corria contra GLOBAL_MS (15 s + reintento = 24 s): pulsar
  // "generar/actualizar" acababa en error declarado aunque el run siguiera
  // corriendo en el backend, y el reintento del usuario lanzaba otro run
  // encima. Mismo presupuesto que el screener: 50 s cabe en el presupuesto
  // de pagina de 60 s y un POST nunca se reintenta aqui.
  PROPPICKS_RUN_MS: 50_000,
  // Joyas (GET /api/propicks/gems) corre el MISMO embudo completo que la
  // corrida (~43 s en A11) mas find_gems, pero su action pedia fast (8 s)
  // y la ruta no estaba en NO_TIMEOUT_RETRY_PATHS: error declarado a los
  // 8 s y reintento automatico = dos embudos completos en paralelo sin
  // candado (A17, el amplificador A11 que deep-value ya cerro en A15).
  // Mismo presupuesto que la corrida y sin reintento; el backend ademas
  // toma el lease del embudo y responde 409 si ya hay uno en curso.
  PROPPICKS_GEMS_MS: 50_000,
  // La sincronizacion de dividendos (POST /api/portfolio/dividends/sync)
  // ingiere los dividendos declarados de cada posicion y cada valor en
  // seguimiento llamando al proveedor por empresa, dentro de la misma
  // peticion. Con el presupuesto global (15 s, sin reintento en POST) una
  // cartera con varias posiciones acababa en error declarado aunque la
  // ingesta siguiera en el backend, y el boton de reintento relanzaba la
  // ingesta encima. Mismo presupuesto que screener/embudo: 50 s cabe en el
  // presupuesto de pagina de 60 s.
  DIVIDENDS_SYNC_MS: 50_000,
  // A20: dos lecturas pesadas que seguian con el presupuesto global
  // (15 s + reintento de timeout = dos ejecuciones en paralelo, el
  // amplificador A11). Radar de oportunidades: quality_for_companies
  // sobre TODAS las senales del ultimo barrido (universo ~2.139) en
  // cada carga, sin cache. Backtest DCA: en cache-miss descarga el
  // historico Yahoo completo dentro de la peticion. 30 s, como
  // deep-value/insider, y sin reintento (NO_TIMEOUT_RETRY_PATHS).
  RADAR_OPPORTUNITIES_MS: 30_000,
  DCA_BACKTEST_MS: 30_000,
  // Recomendaciones por lotes (hasta 60 tickers en secuencia): ver
  // RECOMMENDATIONS_TIMEOUT_MS en lib/research/recommendations.ts, que es
  // también el plazo del esqueleto de /recomendaciones.
  RECOMMENDATIONS_MS: RECOMMENDATIONS_TIMEOUT_MS,
  // Track record ProPicks (855 selecciones): reconstruirlo en frío no cabe
  // en el presupuesto fast de 8 s y el reintento apilaba una segunda
  // reconstrucción completa sobre la primera (amplificador A11). 30 s una
  // sola vez; el backend además sirve caché fechada de 15 min.
  TRACK_RECORD_MS: 30_000,
  // /track-record (tesis + libro de decisiones): el motor en frío tarda
  // ~10 s en arrancar y cada lectura pedía 8 s con reintento = dos
  // lecturas pesadas en paralelo por panel. 20 s una sola vez.
  THESIS_TRACK_RECORD_MS: 20_000,
  // Alertas (bandeja/muestra/campana): la proyección exacta tria las
  // ~51.685 abiertas en frío (11 s medidos el 2026-12-15; en caliente
  // sirve de la caché singleflight del backend). Con el presupuesto
  // global (15 s + reintento de 8 s) la página esperaba ~24 s y el
  // reintento apilaba otra lectura sobre el motor justo en frío
  // (amplificador A11). 30 s una sola vez, sin reintento
  // (NO_TIMEOUT_RETRY_PATHS): cabe la proyección fría y el reintento
  // manual ya entra en caliente.
  ALERTS_MS: ALERTS_ENGINE_TIMEOUT_MS,
  // Lista DCA: payload cacheado en Redis 5 min por tenant, pero en
  // frío recalcula watchlist+cartera+estados; con 15 s + reintento el
  // segundo intento competía con el cálculo que iba a llenar la
  // caché. Mismo criterio: 30 s una sola vez, sin reintento. (El
  // backtest ya tenía el suyo; hit-rates comparte ruta y criterio.)
  DCA_SIGNALS_MS: 30_000,
  // Inversores (lista/ficha/cartera/most-bought/overlap): en caliente
  // responde en decenas de ms, pero la primera lectura tras un reinicio
  // del motor tardó 23,2 s en producción (2026-12-15 15:47 UTC, log
  // «slow request GET /api/investors 200») y sus actions piden fast
  // (8 s + reintento de 8 s): la página declaraba «motor no disponible»
  // aunque el backend acababa respondiendo 200, y el reintento apilaba
  // una segunda lectura sobre el motor en frío (amplificador A11).
  // Mismo criterio que alertas: 30 s una sola vez, sin reintento
  // (NO_TIMEOUT_RETRY_PATHS).
  INVESTORS_MS: 30_000,
  // Riesgo de cartera (GET /api/risk/dashboard) y nota de calidad/foso
  // (GET /api/companies/{ticker}/metrics/calculated, de donde sale
  // quality_moat_score_v2): lecturas ligeras de BD persistida, pero la
  // primera pedía el presupuesto global (15 s + reintento de 8 s) y la
  // segunda fast (8 s + reintento de 8 s, compitiendo con el resto de
  // lecturas paralelas de la ficha). Con el motor en frío (~10 s de
  // arranque, 23,2 s medidos en inversores) /risk declaraba «motor
  // desconectado» y la nota cualitativa desaparecía como si no existiera
  // evaluación, aunque el backend acababa respondiendo. Mismo criterio
  // que alertas/inversores: 30 s una sola vez, sin reintento de timeout
  // (NO_TIMEOUT_RETRY_PATHS); si aun así falla, la pantalla lo dice y
  // ofrece reintento manual, sin inventar la nota.
  RISK_DASHBOARD_MS: 30_000,
  CALCULATED_METRICS_MS: 30_000,
  // Snapshot de ficha (GET /api/companies/{ticker}/snapshot): es la puerta
  // de entrada de /research/[ticker] y pedía fast (8 s), por debajo del
  // arranque en frío del motor (~10 s, ver arriba) y compitiendo con el
  // abanico de lecturas paralelas de la ficha. Resultado intermitente:
  // timeout a los 8 s, reintento duplicando la lectura sobre el motor ya
  // saturado y «motor desconectado» (ASTS/BRK-B) aunque el backend
  // respondía segundos después; las secciones que sí llegaban pintaban
  // precio de cabecera mientras valoración/WACC salían N/D. Mismo criterio
  // que métricas calculadas: 30 s una sola vez, sin reintento de timeout
  // (NO_TIMEOUT_RETRY_PATHS).
  COMPANY_SNAPSHOT_MS: 30_000,
  // Veredictos de Estrategia (GET /api/strategy-lab/verdicts): lectura de
  // filas guardadas + resumen del panel (sesiones comunes de 9 series).
  // Con el presupuesto global (15 s + reintento de 8 s) y el motor en frio
  // o saturado, la pagina declaraba «motor no responde» sin veredicto y el
  // reintento duplicaba la lectura sobre el motor ya lento (amplificador
  // A11). Mismo criterio que alertas/inversores: 30 s una sola vez, sin
  // reintento (NO_TIMEOUT_RETRY_PATHS).
  STRATEGY_LAB_VERDICTS_MS: 30_000,
} as const;

export type ResearchRequestInit = RequestInit & {
  /** Timeout explícito en milisegundos para esta llamada. */
  timeoutMs?: number;
  /** Fuerza el presupuesto corto de lectura (8s). */
  fast?: boolean;
  /**
   * false = un timeout propio NO se reintenta (por defecto sí, una vez). Para
   * lecturas pesadas o no críticas: reintentar reenvía el trabajo al backend,
   * que no cancela el intento abortado, y alarga la página hasta
   * timeoutMs + 1 s + min(timeoutMs, 8 s).
   */
  retryOnTimeout?: boolean;
  /** false = no automatic retry after a rate-limit response. */
  retryOnRateLimit?: boolean;
  /** Override only the retry for a short 503 Retry-After, not for 429. */
  retryOnBusy503?: boolean;
};

const SCREENER_RUN_PATH = /^\/api\/screeners\/(run|screens\/\d+\/run)$/;
// DCA pesado (30 s una sola vez, ver DCA_SIGNALS_MS): la lista y sus
// lecturas por ticker (hit-rates; backtest tiene además el suyo). Fuera
// quedan las lecturas ligeras con presupuesto global y reintento:
// manual-runs (sondeo de la evaluación manual, con o sin id) y la card
// de un ticker (/<ticker>/card; su caller ya pide 20 s explícitos).
// Una sola constante para timeout y no-reintento: duplicar el patrón
// fue lo que dejó la card capturada por los 30 s contra su test.
const DCA_SIGNALS_HEAVY_PATH =
  /^\/api\/watchlist\/dca-signals(\?|$|\/(?!(?:manual-runs(?:\/|\?|$)|[^/]+\/card(?:\?|$))))/;
const PROPPICKS_RUN_PATH = /^\/api\/propicks\/runs$/;
// A14: lecturas pesadas cuyo timeout NO se reintenta nunca, aunque el caller
// no pase retryOnTimeout:false. El backend no cancela el intento abortado:
// reintentar apila una segunda ejecucion completa encima de la primera justo
// cuando el motor ya va lento (amplificador del incidente A11: deep-value
// con presupuesto fast de 8 s + reintento de 8 s = dos cribados en paralelo
// reteniendo pool; insider/signals = dos escaneos EDGAR de hasta 20 Form 4).
const NO_TIMEOUT_RETRY_PATHS = [
  // Noticias: tras el presupuesto normal, mostrar el reintento manual con
  // los filtros de la página en vez de duplicar el trabajo de la lista.
  /^\/api\/news(\?|$)/,
  /^\/api\/propicks\/deep-value(\/|\?|$)/,
  /^\/api\/insider\/signals(\?|$)/,
  /^\/api\/propicks\/gems(\?|$)/,
  // A20: radar (calidad sobre todo el barrido), backtest DCA (descarga
  // Yahoo en cache-miss) y unified (su action ya pasa
  // retryOnTimeout:false con presupuesto de 4 s; aqui queda cerrado
  // para cualquier caller futuro).
  /^\/api\/propicks\/radar\/opportunities(\?|$)/,
  /^\/api\/watchlist\/dca-signals\/[^/]+\/backtest(\?|$)/,
  /^\/api\/propicks\/unified(\?|$)/,
  // Recomendaciones: lote pesado con presupuesto propio de 30 s; reintentar
  // apila un segundo lote completo sobre el primero (amplificador A11).
  /^\/api\/recommendations(\/|\?|$)/,
  // Track record: reconstrucción completa de las selecciones; reintentar
  // tras el timeout duplica el trabajo justo en carga fría.
  /^\/api\/propicks\/track-record(\?|$)/,
  /^\/api\/thesis-track-record(\?|$)/,
  /^\/api\/decision-ledger(\?|$)/,
  // Alertas: proyección de las abiertas en frío; reintentar apila otra
  // lectura sobre el motor (ver ALERTS_MS). Cubre bandeja, muestra,
  // campana y reglas; telegram-status es ligero y conserva el
  // presupuesto global con reintento. Las mutaciones no son GET.
  /^\/api\/alerts(\?|$|\/(?!telegram-status(\?|$)))/,
  // DCA: lista/hit-rates/backtest comparten criterio (ver
  // DCA_SIGNALS_HEAVY_PATH); manual-runs y la card de un ticker son
  // lecturas ligeras y conservan el reintento global.
  DCA_SIGNALS_HEAVY_PATH,
  // Inversores: presupuesto propio de 30 s (ver INVESTORS_MS); reintentar
  // tras el timeout duplica la lectura justo en carga fría.
  /^\/api\/investors(\/|\?|$)/,
  // Riesgo y métricas calculadas: presupuesto propio de 30 s (ver
  // RISK_DASHBOARD_MS/CALCULATED_METRICS_MS); reintentar tras el timeout
  // duplica la lectura justo en carga fría.
  /^\/api\/risk\/dashboard(\?|$)/,
  /^\/api\/companies\/[^/]+\/metrics\/calculated(\?|$)/,
  // Ficha: snapshot (puerta de entrada, 30 s una sola vez) y valoración /
  // modelo a largo plazo. Estas dos últimas pedían el presupuesto global
  // (15 s) CON reintento de timeout: 15 + 1 + 8 = 24 s, por encima del
  // presupuesto de render de la ficha (20 s), así que la entrada se
  // declaraba «motor desconectado» por presupuesto mientras el reintento
  // duplicaba la lectura pesada en el backend (amplificador A11) y el
  // precio/WACC quedaban N/D junto a una cabecera con precio. Una sola
  // vez dentro del presupuesto: o responde o se declara con reintento
  // manual, sin apilar trabajo.
  /^\/api\/companies\/[^/]+\/snapshot(\?|$)/,
  /^\/api\/valuation\/[^/]+(\?|$)/,
  /^\/api\/companies\/[^/]+\/long-term-model(\?|$)/,
  // Paneles diferidos de la ficha con plazo de cliente ya cerrado:
  // novedades y changes-since abortan en el navegador a los 15 s (el
  // mismo presupuesto global del servidor), así que el reintento
  // (1 s + 8 s) solo duplicaba la consulta en el motor para una
  // respuesta que ya nadie recibía. Extended-quote: la cabecera espera
  // 20 s y la ruta acota a 18 s en un solo intento; reintentar tras el
  // timeout apilaba otra descarga Yahoo sobre la primera (el backend
  // ahora comparte vuelo por ticker, pero el segundo intento seguía
  // ocupando conexión y threadpool). Una sola vez dentro del plazo:
  // o llega o el panel declara no disponible.
  /^\/api\/companies\/[^/]+\/novedades(\?|$)/,
  /^\/api\/companies\/[^/]+\/changes-since(\?|$)/,
  /^\/api\/companies\/[^/]+\/extended-quote(\?|$)/,
  // Estrategia: veredictos con presupuesto propio de 30 s (ver
  // STRATEGY_LAB_VERDICTS_MS); reintentar tras el timeout duplica la
  // lectura del panel justo en carga fria. La corrida POST /runs ya pide
  // 55 s explicitos y un POST nunca se reintenta aqui.
  /^\/api\/strategy-lab\/verdicts(\?|$)/,
];
const DIVIDENDS_SYNC_PATH = /^\/api\/portfolio\/dividends\/sync$/;

export function researchTimeoutFor(
  path: string,
  method = 'GET',
  init: Pick<ResearchRequestInit, 'timeoutMs' | 'fast'> = {},
): number {
  if (Number.isFinite(init.timeoutMs) && (init.timeoutMs as number) > 0) {
    return Math.floor(init.timeoutMs as number);
  }
  if (path === '/api/chat' && method.toUpperCase() === 'POST') {
    return RESEARCH_TIMEOUTS.CHAT_MS;
  }
  if (method.toUpperCase() === 'POST' && SCREENER_RUN_PATH.test(path)) {
    return RESEARCH_TIMEOUTS.SCREENER_RUN_MS;
  }
  if (method.toUpperCase() === 'POST' && PROPPICKS_RUN_PATH.test(path)) {
    return RESEARCH_TIMEOUTS.PROPPICKS_RUN_MS;
  }
  if (method.toUpperCase() === 'POST' && DIVIDENDS_SYNC_PATH.test(path)) {
    return RESEARCH_TIMEOUTS.DIVIDENDS_SYNC_MS;
  }
  // El escaneo live de EDGAR no cabe en el presupuesto "fast" de navegacion.
  if (method.toUpperCase() === 'GET' && path.startsWith('/api/insider/signals')) {
    return RESEARCH_TIMEOUTS.INSIDER_SCAN_MS;
  }
  // Joyas: embudo completo, presupuesto de corrida aunque pida fast (A17).
  if (method.toUpperCase() === 'GET' && /^\/api\/propicks\/gems(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.PROPPICKS_GEMS_MS;
  }
  // Deep value + radar: presupuesto propio aunque el caller pida fast (A15).
  if (method.toUpperCase() === 'GET' && /^\/api\/propicks\/deep-value(\/|\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.DEEP_VALUE_MS;
  }
  // Recomendaciones por lotes: presupuesto propio aunque el caller pida fast.
  if (method.toUpperCase() === 'GET' && /^\/api\/recommendations(\/|\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.RECOMMENDATIONS_MS;
  }
  // A20: radar de oportunidades y backtest DCA, mismo criterio.
  if (method.toUpperCase() === 'GET' && /^\/api\/propicks\/radar\/opportunities(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.RADAR_OPPORTUNITIES_MS;
  }
  if (method.toUpperCase() === 'GET' && /^\/api\/watchlist\/dca-signals\/[^/]+\/backtest(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.DCA_BACKTEST_MS;
  }
  if (method.toUpperCase() === 'GET' && /^\/api\/propicks\/track-record(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.TRACK_RECORD_MS;
  }
  if (method.toUpperCase() === 'GET' && /^\/(api\/thesis-track-record|api\/decision-ledger)(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.THESIS_TRACK_RECORD_MS;
  }
  // Alertas y DCA: presupuesto propio aunque el caller pida fast.
  if (method.toUpperCase() === 'GET' && /^\/api\/alerts(\?|$|\/(?!telegram-status(\?|$)))/.test(path)) {
    return RESEARCH_TIMEOUTS.ALERTS_MS;
  }
  if (method.toUpperCase() === 'GET' && DCA_SIGNALS_HEAVY_PATH.test(path)) {
    return RESEARCH_TIMEOUTS.DCA_SIGNALS_MS;
  }
  // Inversores: presupuesto propio aunque el caller pida fast (ver INVESTORS_MS).
  if (method.toUpperCase() === 'GET' && /^\/api\/investors(\/|\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.INVESTORS_MS;
  }
  // Riesgo de cartera y nota de calidad: presupuesto propio aunque el
  // caller pida fast (ver RISK_DASHBOARD_MS/CALCULATED_METRICS_MS).
  if (method.toUpperCase() === 'GET' && /^\/api\/risk\/dashboard(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.RISK_DASHBOARD_MS;
  }
  if (method.toUpperCase() === 'GET' && /^\/api\/companies\/[^/]+\/metrics\/calculated(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.CALCULATED_METRICS_MS;
  }
  // Snapshot de ficha: presupuesto propio aunque el caller pida fast
  // (ver COMPANY_SNAPSHOT_MS). El lote /snapshots y /snapshot/refresh
  // quedan fuera: no son esta lectura.
  if (method.toUpperCase() === 'GET' && /^\/api\/companies\/[^/]+\/snapshot(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.COMPANY_SNAPSHOT_MS;
  }
  // Veredictos de Estrategia: presupuesto propio aunque el caller pida fast.
  if (method.toUpperCase() === 'GET' && /^\/api\/strategy-lab\/verdicts(\?|$)/.test(path)) {
    return RESEARCH_TIMEOUTS.STRATEGY_LAB_VERDICTS_MS;
  }
  const fastHomeOrPortfolioPath =
    path.startsWith('/api/portfolio/') ||
    path === '/api/portfolio/summary' ||
    path === '/api/portfolio/positions' ||
    path === '/api/watchlist' ||
    path === '/api/market/indices' ||
    path === '/api/market/movers';
  return method.toUpperCase() === 'GET' && (init.fast === true || fastHomeOrPortfolioPath)
    ? RESEARCH_TIMEOUTS.GET_FAST_MS
    : RESEARCH_TIMEOUTS.GLOBAL_MS;
}

export function requestSignal(external: AbortSignal | null | undefined, timeoutMs: number): AbortSignal {
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  if (!external) return timeoutSignal;
  // Hay que respetar ambos límites: el del caller y el presupuesto de la app.
  if (typeof AbortSignal.any === 'function') {
    return AbortSignal.any([external, timeoutSignal]);
  }
  const controller = new AbortController();
  const abort = (source: AbortSignal) => () => controller.abort(source.reason);
  const onExternalAbort = abort(external);
  const onTimeoutAbort = abort(timeoutSignal);
  if (external.aborted) controller.abort(external.reason);
  else if (timeoutSignal.aborted) controller.abort(timeoutSignal.reason);
  else {
    external.addEventListener('abort', onExternalAbort, { once: true });
    timeoutSignal.addEventListener('abort', onTimeoutAbort, { once: true });
  }
  return controller.signal;
}

async function responseError(response: Response, path: string): Promise<never> {
  let detail = `${response.status} ${response.statusText}`.trim();
  let validationFields: string[] = [];
  let domainCode: string | null = null;
  try {
    const payload: unknown = await response.json();
    detail = researchErrorDetail(payload, detail);
    // Códigos pydantic crudos: el mensaje ya va traducido para la UI, así que
    // quien clasifique (ledgerRejection) no puede depender de él.
    validationFields = researchErrorFields(payload);
    domainCode = researchErrorCode(payload);
  } catch {
    // Preserve the HTTP status when the backend did not return JSON.
  }
  const retryAfter = response.headers.get('Retry-After');
  throw new AppError(detail, 'RESEARCH_API_ERROR', response.status, {
    path,
    ...(domainCode ? { domainCode } : {}),
    ...(validationFields.length ? { validationFields } : {}),
    ...(response.status === 429 || (response.status === 503 && retryAfter !== null)
      ? { retryAfter, retryAfterSeconds: researchRetryAfterSeconds(retryAfter) } : {}),
  });
}

export async function researchRequest<T>(
  path: string,
  init: ResearchRequestInit = {},
): Promise<T> {
  const { timeoutMs: _timeoutMs, fast: _fast, retryOnTimeout: _retryOnTimeout, retryOnRateLimit: _retryOnRateLimit, retryOnBusy503: _retryOnBusy503, ...requestInit } = init;
  const method = (requestInit.method ?? 'GET').toUpperCase();
  const timeoutMs = researchTimeoutFor(path, method, init);
  const normalized = await normalizeResearchBody(requestInit.body ?? null);
  const buildHeaders = async () => {
    // La identidad firmada lleva nonce de un solo uso: cada intento (incluido
    // el retry tras un 429) necesita cabeceras nuevas.
    const identityHeaders = await researchIdentityHeaders({
      method,
      path,
      body: normalized.body ?? null,
    });
    const headers = new Headers(requestInit.headers);
    for (const [key, value] of Object.entries(identityHeaders)) headers.set(key, value);
    if (normalized.contentType && !headers.has('Content-Type')) {
      headers.set('Content-Type', normalized.contentType);
    } else if (requestInit.body && !(requestInit.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    return headers;
  };

  const doFetch = async (budgetMs?: number) => {
    const headers = await buildHeaders();
    const fetchInit = {
      ...requestInit,
      body: normalized.body ?? undefined,
      headers,
      cache: requestInit.cache ?? 'no-store',
      signal: requestSignal(requestInit.signal, budgetMs ?? remainingMs()),
    };
    // Scope to the verified signed principal, language and every other stable
    // header. A fresh nonce/signature does not make an otherwise identical GET
    // distinct. Unknown/unsigned identities and caller-owned cancellation are
    // never shared. Writes are never shared, even when their body is identical.
    const tenant = headers.get('X-CavaAI-Tenant');
    const user = headers.get('X-CavaAI-User');
    const mayShare = method === 'GET' && tenant && user && !requestInit.signal
      && normalized.body == null
      && Object.keys(requestInit).every(key => ['method', 'headers', 'cache'].includes(key));
    if (!mayShare) return fetch(`${BACKEND_URL}${path}`, fetchInit);
    const volatile = new Set(['x-cavaai-nonce', 'x-cavaai-timestamp', 'x-cavaai-signature', 'x-cavaai-email-signature', 'x-cavaai-username-signature']);
    const stableHeaders = Array.from(headers.entries()).filter(([name]) => !volatile.has(name));
    const key = JSON.stringify([BACKEND_URL, method, path, timeoutMs, fetchInit.cache, stableHeaders]);
    let pending = pendingReads.get(key);
    if (!pending) {
      pending = fetch(`${BACKEND_URL}${path}`, fetchInit);
      pendingReads.set(key, pending);
      // Cleanup on both success and failure, without an unhandled finally()
      // rejection. No result survives the end of this pending network read.
      void pending.then(() => pendingReads.delete(key), () => pendingReads.delete(key));
    }
    // Response bodies are one-shot streams. Each caller gets its own clone.
    return (await pending).clone();
  };

  // Deadline compartido: el peor caso real (intento + espera 429 + reintento)
  // queda acotado por timeoutMs en lugar de multiplicarlo. Sin esta cota un
  // GET lento (~15s) seguido de 429 disparaba ~35s de función en Vercel y la
  // plataforma devolvía un 504 crudo antes de que la página pudiera degradar.
  const deadlineMs = Date.now() + timeoutMs;
  const remainingMs = () => Math.max(deadlineMs - Date.now(), 1);

  // Atribución de latencia por llamada al backend: UNA línea por request con
  // método, ruta, resultado y milisegundos totales (incluido el retry 429).
  // Motivo: atribuir los 4,6 s medidos de la pestaña Finanzas (5-nov-2026) a
  // sus endpoints concretos; la telemetría por workspace no llega a los logs.
  const startedAt = Date.now();
  const logCall = (outcome: string) => {
    console.info(`[research-api] ${method} ${path} ${outcome} ${Date.now() - startedAt}ms`);
  };

  let response: Response;
  try {
    response = await doFetch();
    // One retry at most, only after the FULL positive Retry-After. Missing,
    // invalid, zero and negative values use a safe 60s fallback. If the wait
    // does not fit the caller's existing deadline, surface 429 immediately.
    // Never turn a 60s lockout into repeated 5s retries.
    // Un 503 con Retry-After CORTO (<=5 s: pool de BD saturado o admision,
    // que responden 1-2 s) es saturacion transitoria: mismo unico reintento
    // dentro del deadline en vez de declarar error a la primera. Un 503 con
    // Retry-After largo (cola de trabajos caida, 30 s) o sin cabecera no se
    // reintenta: no es una espera corta y el error debe verse ya.
    const retryAfterHeader = response.headers.get('Retry-After');
    const shortBusy503 = response.status === 503 && retryAfterHeader !== null
      && Number.isFinite(Number(retryAfterHeader)) && Number(retryAfterHeader) > 0
      && Number(retryAfterHeader) <= 5;
    const retryRateLimit = response.status === 429 && init.retryOnRateLimit !== false;
    const retryBusy = shortBusy503 && (init.retryOnBusy503 ?? init.retryOnRateLimit) !== false;
    if ((retryRateLimit || retryBusy) && (method === 'GET' || method === 'HEAD')) {
      const raw = retryAfterHeader;
      const numeric = raw?.trim() ? Number(raw) : NaN;
      const seconds = Number.isFinite(numeric) ? numeric : raw ? (Date.parse(raw) - Date.now()) / 1000 : NaN;
      const waitMs = Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds * 1000) : 60_000;
      const budgetLeftMs = deadlineMs - Date.now();
      if (budgetLeftMs > waitMs + 250) {
        // Release the rejected body's stream before waiting.
        void response.body?.cancel().catch(() => {});
        await new Promise((resolve) => setTimeout(resolve, waitMs));
        if (!requestInit.signal?.aborted && deadlineMs - Date.now() > 250) response = await doFetch();
      }
    }
  } catch (error) {
    const mapFetchError = (cause: unknown, budgetMs: number): ExternalAPIError => {
      const timedOut = cause instanceof DOMException && cause.name === 'TimeoutError';
      const abortedByCaller = cause instanceof DOMException && cause.name === 'AbortError';
      const detail = timedOut
        ? `timeout de ${budgetMs} ms`
        : abortedByCaller
          ? 'cancelado por el llamador'
          : 'fetch fallido';
      logCall(detail);
      return new ExternalAPIError(
        `Research engine unavailable for ${path} (${detail}); reintenta en unos segundos.`,
        'research-engine',
        cause,
      );
    };
    // Solo el timeout PROPIO de una lectura idempotente: la cancelación del
    // llamador y los fallos de red no reintentan aquí (el motor caído ya lo
    // cubre el reintento automático de la página).
    const retryableTimeout =
      error instanceof DOMException && error.name === 'TimeoutError'
      && (method === 'GET' || method === 'HEAD')
      && init.retryOnTimeout !== false
      && !NO_TIMEOUT_RETRY_PATHS.some((pattern) => pattern.test(path))
      && !requestInit.signal?.aborted;
    const retryBudgetMs = Math.min(
      timeoutMs,
      TIMEOUT_RETRY_BUDGET_CAP_MS,
      PLATFORM_PAGE_BUDGET_MS - timeoutMs - TIMEOUT_RETRY_BACKOFF_MS,
    );
    if (!retryableTimeout || retryBudgetMs < TIMEOUT_RETRY_MIN_BUDGET_MS) throw mapFetchError(error, timeoutMs);
    // Sin log intermedio: el contrato de telemetría es UNA línea por request
    // (test pineado); solo se loguea el desenlace final.
    await new Promise((resolve) => setTimeout(resolve, TIMEOUT_RETRY_BACKOFF_MS));
    if (requestInit.signal?.aborted) throw mapFetchError(error, timeoutMs);
    try {
      response = await doFetch(retryBudgetMs);
    } catch (retryError) {
      throw mapFetchError(retryError, retryBudgetMs);
    }
  }

  logCall(String(response.status));
  if (!response.ok) await responseError(response, path);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}
