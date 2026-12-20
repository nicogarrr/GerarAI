// @ts-expect-error TS5097: extensión explícita para los guards de node --experimental-strip-types.
import { alertSourceForm, alertSourceHeadline, looksEnglishTemplate } from './card-copy.ts';
// @ts-expect-error TS5097: extensión explícita para los guards de node --experimental-strip-types.
import { newsGenreTier, sameStoryRewrite } from '../news-display.ts';

/**
 * Alertas disparadas agrupadas por importancia y contexto (P6).
 *
 * Contexto = ticker cuando la alerta es de una empresa; si no, su tipo
 * (resumen diario, cartera…). Dentro de cada banda de estado manda
 * primero la severidad pintada: una crítica va delante de cualquier
 * alta, también si la alta es de tu mayor posición y la crítica de
 * un valor que no tienes (antes el ámbito de cartera iba primero y
 * una alta del 11-dic encabezaba sobre diez críticas). A igual
 * severidad, tus posiciones y los avisos generales van antes que
 * los valores fuera de cartera; después, el peso y el disparo más
 * reciente (el mismo orden determinista de la bandeja del
 * servidor, declarado en la UI).
 * Dentro del grupo manda el triaje (accionables primero, resueltas
 * al final).
 * Nada se descarta ni se fusiona: agrupar solo ordena la lectura.
 */
export type TriggeredGroupable = {
  id: number;
  companyId?: number | null;
  severity: string;
  alert_type: string;
  ticker: string | null;
  triggeredAt: string | null;
  createdAt: string;
  /** Estado de triaje cuando consta (open/acknowledged/resolved/snoozed). */
  status?: string;
  /** Una URL permite contrastar la noticia, pero no sustituye al titular. */
  title?: string;
  sourceUrl?: string | null;
  /** Nombre de fuente declarado (sin URL): basta para alta, no para crítica. */
  sourceName?: string | null;
  eventForm?: string | null;
  /** Fecha del hecho con fuente; sin ella manda el disparo/creación. */
  eventDate?: string | null;
  eventHeadline?: string | null;
  publicSourceHeadline?: string | null;
  /** Dirección del hecho (positive/negative/neutral/mixed) cuando consta. */
  impactDirection?: string | null;
  /** Peso (%) de la empresa en tus posiciones; ausente si no la tienes. */
  portfolioWeightPct?: number | null;
};

/** Peso válido o 0: sin posición (o dato corrupto) no prioriza. */
export function portfolioWeight(item: TriggeredGroupable): number {
  const weight = item.portfolioWeightPct;
  return typeof weight === 'number' && Number.isFinite(weight) && weight > 0 ? weight : 0;
}

/**
 * Ámbito de cartera para separar la cola: 0 = tus posiciones y avisos
 * generales (sin empresa: resumen, cartera, sistema); 1 = empresa que
 * no tienes. Un insider sin empresa enlazada es de un emisor concreto
 * aunque no traiga ticker, no un aviso general. Espejo del ámbito de
 * _ordered_inbox/_alert_sample en el servidor: si difirieran, Inicio
 * reordenaría la página de la bandeja a otro criterio y el titular
 * dejaría de ser el head de esa página.
 */
export function alertPortfolioScope(item: TriggeredGroupable): 0 | 1 {
  if (portfolioWeight(item) > 0) return 0;
  const hasCompany = Boolean(item.ticker?.trim()) || item.companyId != null
    || item.alert_type.toLowerCase().startsWith('insider');
  return hasCompany ? 1 : 0;
}

/** Para destacar un aviso exigimos el hecho que la tarjeta puede enseñar:
 * el titular de origen o el tipo de documento reconocido. Publicar una
 * noticia solo con enlace sigue siendo útil para que se pueda contrastar.
 * La fuente sigue la misma regla que el triaje del servidor
 * (alert_triage.effective_severity): crítica solo con URL verificable;
 * alta con fuente declarada. Sin esto, una copia antigua sin fuente se
 * pintaba crítica en Inicio/bandeja mientras la campana no la contaba. */
const GENERIC_HEADLINE = /^(revision necesaria|revisión necesaria|review needed|noticia material|material news|sin titular|untitled|alerta de revision|alerta de revisión|alerta|alert|sin titulo|sin título)\b/i;

/** Titular concreto, mismo criterio que alert_triage._headline_ok: un
 *  titular plantilla o de menos de tres palabras no sostiene crítica/alta
 *  en la campana, así que tampoco la pinta la lista (antes «Titular real»
 *  se veía crítica en la muestra y media en el conteo). */
export function hasVerifiableHeadline(item: TriggeredGroupable): boolean {
  if (alertSourceForm(item)) return true;
  const headline = alertSourceHeadline(item)?.trim() ?? '';
  if (!headline || GENERIC_HEADLINE.test(headline)) return false;
  return headline.split(/\s+/).filter(Boolean).length >= 3;
}

export function needsHeadlineReview(item: TriggeredGroupable): boolean {
  return triggeredFamily(item.alert_type) === 'news' && !hasVerifiableHeadline(item);
}

/**
 * Severidad que se pinta y ordena. Una noticia «crítica» o «alta» sin
 * titular ni formulario reconocible no puede encabezar la lista como crítica:
 * se degrada a media en la vista (la fila y la regla del usuario no se
 * tocan; auditoría 2026-12-14: cientos de «críticas» sin titular/fuente).
 * Las alertas que no son de noticia (precio, cartera, resumen) conservan
 * su severidad: su evidencia es la propia condición disparada.
 */
const GENERIC_TITLE = /^(revision necesaria|revisión necesaria|review needed|noticia material|material news|sin titular|untitled|alerta de revision|alerta de revisión)\b/i;

/** Familia del hecho para agrupar por empresa+tipo: la misma empresa con
 *  una noticia y un cruce de precio son dos trabajos distintos, no un
 *  grupo mezclado. Espejo de alert_triage._family. */
export function triggeredFamily(alertType: string): string {
  const kind = alertType.toLowerCase();
  if (kind.includes('news') || kind === 'thesis_invalidation') return 'news';
  if (kind.startsWith('insider')) return 'insider';
  if (kind.includes('filing') || kind === 'new_filing' || kind === 'earnings_release') return 'filing';
  if (kind.startsWith('price')) return 'price';
  return kind;
}

// Oportunidad/resumen/seguimiento: nunca crítica ni alta en la vista,
// aunque una copia antigua traiga la severidad guardada al máximo.
// Espejo de alert_triage.OPPORTUNITY_PREFIXES.
const OPPORTUNITY_PREFIXES = [
  'dca', 'valuation', 'daily_digest', 'session_briefing', 'screener',
  'screen_', 'savings', 'portfolio_data', 'earnings_reminder',
  'macro_reminder', 'entry_level', 'watchlist_digest',
];

// Estado del sistema (watchdogs/pruebas): visible como mucho media en
// la bandeja de inversión. Espejo de alert_triage.SYSTEM_STATE_TYPES.
const SYSTEM_STATE_TYPES = new Set([
  'queue_stuck', 'queue_deadletter_growth', 'source_health',
  'source_freshness', 'db_connection', 'delivery_test',
  'typesafe_credit_exhausted',
]);

// Estado que se sustituye a sí mismo (nivel, periódico, recordatorio,
// sistema): la copia vigente pliega a las anteriores también en la
// muestra de Inicio. Espejo de alert_triage.state_key.
const STATE_LEVEL_PREFIXES = ['dca_level', 'valuation_level', 'entry_level'];
const PERIODIC_STATE_TYPES = new Set([
  'daily_digest', 'session_briefing', 'watchlist_digest',
]);
const REMINDER_STATE_PREFIXES = [
  'earnings_reminder', 'macro_reminder', 'macro_event',
  'savings', 'portfolio_data',
];

// Genérica de mercado / lifestyle / suceso / explicador sin hecho
// material de la empresa: visible, pero no encabeza como crítica/alta.
// Espejo COMPLETO de alert_triage._GENERIC_NEWS/_MATERIAL_EVENT: el
// espejo reducido dejaba pintar «Crítica» en Inicio/lista (copia
// guardada) titulares que la campana ya contaba como media —«Dow
// rises…», tragedia sin hecho, career advice, reseña de videojuego,
// «qué saber de la bolsa»—, y badge y lista no cuadraban. El servidor
// sigue siendo la autoridad del conteo; esto evita re-pintar la copia.
const GENERIC_NEWS = /\b(?:stock market|wall street|market)\s+(?:today|wrap|recap|update|live)\b|\bstocks?\s+(?:to watch|making the biggest moves|in focus)\b|\bwhat to know\b[^.]{0,60}\b(?:market|stocks?|wall street)\b|\b(?:dow|s&p(?:\s?500)?|nasdaq|ibex(?:\s?35)?|stocks?|shares?)\s+(?:rises?|rose|falls?|fell|closes?|closed|opens?|opened|edges?|slips?|gains?|drops?|dropped|climbs?|sinks?|sube|baja|cae|cierra|abre)\b|\b(?:parenting|crianza|horoscope|hor[oó]scopo|recipe|receta|celebrity|famos[oa]s?|wedding|boda|divorce|divorcio|gift guide|gu[ií]a de regalos|career (?:advice|coach|tips|expert|change|pivot)|indispensable at work|work-life balance|salary negotiation|red carpet|alfombra roja|dating|relationship advice)\b|\b(?:review|rese[ñn]a|gameplay)\b[^.]{0,80}\b(?:game|videojuego|videogame|xbox|playstation|nintendo|dlc|trailer|tr[aá]iler|movie|pel[ií]cula|restaurant|restaurante)\b|\b(?:dies|died|killed|dead|death|shooting|shot|murder\w*|crash\w*|accident|fire|flood|earthquake|hurricane|tragedy|victims?|injured|stabbing|robbery|kidnapping|overdose|suicide|drowning|muere|muri[oó]|fallece|falleci[oó]|asesin\w*|tiroteo|accidente|incendio|inundaci[oó]n|terremoto|hurac[aá]n|tragedia|v[ií]ctimas?|heridos?|atraco|secuestro|sobredosis|suicidio|ahogamiento)\b|\b(?:bolsa|mercado|wall street|ibex(?:\s?35)?)\s+(?:hoy|en directo|al cierre|a la apertura)\b|\b(?:cierre|apertura)\s+de\s+(?:la bolsa|wall street|los mercados?)\b|\b(?:valores|acciones)\s+(?:a seguir|a vigilar|que seguir)\b|\bqu[eé]\s+saber\b[^.]{0,60}\b(?:bolsa|mercado|acciones)\b|\b(?:best|top)\s+(?:stocks?|acciones)\s+(?:to buy|para comprar|now|ahora)\b|\bstocks?\s+to buy now\b|\bacciones\s+para comprar ahora\b|\bwhy\s+[^.]{0,60}\bstock\s+is\s+(?:rising|falling|up|down)\b|\bpor qu[eé]\s+(?:sube|baja|cae)\s+[^.]{0,40}\bhoy\b|\b(?:dow|s&p(?:\s?500)?|nasdaq|stock|index)\s+futures\s+(?:rise|rose|fall|fell|edge|edges|slip|slips|gain|gains|drop|drops|climb|climbs|mixed|flat|higher|lower)\b|\b(?:european|asian|global)\s+stocks?\s+(?:open|opens|opened|close|closes|closed|rise|rose|fall|fell|edge|edges|higher|lower|mixed)\b|\bibex\s?35\s+(?:abre|abren|cierra|cierran|sube|suben|baja|bajan|cae|caen)\b|\b(?:la\s+)?bolsa(?:\s+espa[ñn]ola)?\s+(?:abre|abren|cierra|cierran|sube|suben|baja|bajan|cae|caen)\b|\b(?:premarket|after[- ]hours|midday|morning)\s+(?:movers|wrap|recap)\b|\bmarket\s+(?:movers|snapshot|summary)\b/i;
const MATERIAL_EVENT = /\b(?:earnings|revenue|guidance|merger|acquisition|takeover|bankruptcy|fraud|halt|default|delist\w*|going concern|restatement|dilution|offering|sec charges?|lawsuit|antitrust|fda|approval|dividend|buyback|layoffs?|recall|investigat\w*|resign\w*|contract|resultados|ingresos|beneficio|fusi[oó]n|adquisici[oó]n|quiebra|demanda|dividendo|despidos|dimite|dimisi[oó]n|contrato|multa|investigaci[oó]n|fed|federal reserve|central bank|rate (?:cut|hike)|interest rates?|inflation|cpi|payrolls|gdp|tariffs?|recession|bce|tipos de inter[eé]s|inflaci[oó]n|aranceles|recesi[oó]n)\b/i;
// La muerte de un directivo sí es hecho material (mismo criterio que
// alert_triage._generic_news): no se degrada por la rama de suceso.
const EXECUTIVE_DEATH = /\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|director general|fundador|presidente|consejero delegado)\b/i;
const DEATH = /\b(?:dies|died|death|muere|fallece)\b/i;

function isGenericNews(headlineText: string): boolean {
  // «Earnings season» es calendario, no hecho de la empresa: no rescata
  // la genérica (espejo de news_relevance.is_generic_market_headline).
  const materialText = headlineText.replace(/\bearnings\s+season\b/i, ' ');
  if (!GENERIC_NEWS.test(headlineText) || MATERIAL_EVENT.test(materialText)) return false;
  return !(EXECUTIVE_DEATH.test(headlineText) && DEATH.test(headlineText));
}

// Hecho rutinario de empresa (seminario/webinar, campaña antifraude,
// nombramiento, lanzamiento, premio, patrocinio): información, no
// urgencia. Espejo de alert_triage._ROUTINE_NEWS/_ROUTINE_OVERRIDE: si
// la lista lo pintara crítica y la campana lo contara media, badge y
// lista dejarían de cuadrar. El hecho grave en el mismo titular
// (dimisión, investigación/acusación, retraso/retirada, resultados…)
// sí puede encabezar.
const ROUTINE_NEWS = /\b(?:seminar|webinar|conference|congress|symposium|summit|workshop|seminario|congreso|jornada|jornadas|conferencia|foro|simposio|cumbre|anti[- ]?fraud (?:awareness|campaign|seminar|webinar|conference|week)|campaña antifraude|semana antifraude|appoint(?:s|ed|ment|ments)?|nombramiento|nombra(?:do|da|miento)?|designa(?:do|da|ción)?|launch(?:es|ed|ing)?|lanzamiento|lanza|presenta (?:su |el |la )?(?:nuevo|nueva)|unveil(?:s|ed)?|introduc(?:es|ed|ing)|award(?:s|ed)?|premio|galardón|sponsor(?:s|ed|ship)?|patrocin\w*|anniversary|aniversario|inaugur\w*)\b/i;
const ROUTINE_OVERRIDE = /\b(?:resign\w*|dimite|dimisi[oó]n|fired|sacked|despid\w*|under investigation|investigation into|investigated for|investigada? por|acusad\w*|charged with|indicted|fraud charges?|lawsuit|demanda|delay(?:s|ed)?|retras\w*|cancel\w*|recall|retirada|banned|prohib\w*|earnings|guidance|merger|acquisition|takeover|bankruptcy|quiebra|fusi[oó]n|adquisici[oó]n|resultados|dividend|dividendo|layoffs?|multa|fine[ds]?|sanción|dies|died|death|muere|fallece)\b/i;

function isRoutineNews(headlineText: string): boolean {
  return ROUTINE_NEWS.test(headlineText) && !ROUTINE_OVERRIDE.test(headlineText);
}

// Género editorial (espejo de alert_triage._genre_cap, que la vista no
// tenía: la copia guardada/muestra pintaba «Crítica/Alta» una opinión o
// lista que la campana ya contaba baja, auditoría 2026-12-16 12:08).
// Opinión/lista como mucho baja; rumor como mucho alta; un filing
// enlazado corrobora el hecho y exime.
const OPINION_LIST = /^\s*(?:opinion|commentary|opinión|comentario)\s*[:|–-]|\b(?:i|we)\s+(?:think|believe|expect|would\s+(?:buy|sell|avoid|own))\b|\bwhy\s+(?:i|we)\s+(?:am\s+|are\s+)?(?:buying|selling|avoiding|bullish|bearish)\b|\bwhy\s+i\s+(?:sold|bought)\b|\bmy\s+take\b|\bin\s+my\s+(?:view|opinion)\b|\bcreo\s+que\b|\bpor\s+qué\s+(?:vendería|compraría|evitaría)\b|\ben\s+mi\s+opinión\b|\b(?:is|looks|seems|remains)\s+(?:still\s+)?(?:overvalued|undervalued)\b|\b(?:overvalued|undervalued)\s+stock\b|\b(?:está|sigue)\s+(?:sobrevalorad[oa]|infravalorad[oa])\b|\btime\s+to\s+(?:sell|buy|trim|exit)\b|\b(?:is|remains)\s+a\s+(?:sell|buy|hold)\b|\bes\s+momento\s+de\s+vender\b|\bwhat\s+investors\s+(?:should|need\s+to)\s+(?:know|do)\b|\bqué\s+deben\s+saber\s+los\s+inversores\b|\bhere'?s\s+why\b[^.?!]{0,60}\b(?:could|might|may|should)\b|^\s*(?:these\s+)?\d{1,2}\s+(?:\w+\s+){0,3}?(?:stocks|shares|etfs?)\b|\b\d{1,2}\s+(?:stocks|shares)\s+(?:that|with|paying|for)\b|\band\s+\d{1,2}\s+other\s+(?:stocks|shares)\b|^\s*(?:estas\s+|los\s+|las\s+)?\d{1,2}\s+(?:\w+\s+){0,2}?(?:acciones|valores|etfs?)\b|\b\d{1,2}\s+(?:acciones|valores)\s+(?:que|con|para|de)\b|\b(?:is|are)\s+[^.?!]{0,60}\b(?:a\s+)?(?:buy|sell|hold)\b[^.?!]{0,30}\?|\bshould\s+(?:you|investors)\s+(?:buy|sell|own|avoid)\b|\bbuy,?\s*sell,?\s*or\s+hold\b|\bbetter\s+buy\b|\bwhich\s+(?:stock\s+)?is\s+(?:the\s+)?(?:better|best)\b|\bprediction\s*[:-]|\bpredicción\s*[:-]|\b\d{1,2}\s+reasons?\s+to\s+(?:buy|sell|own|avoid)\b|\breasons?\s+to\s+(?:buy|sell)\b[^.?!]{0,40}\bstock\b|\bforget\s+[^.?!]{0,40},\s*buy\b|\bif\s+you(?:'d| had)\s+invested\b|\b(?:smartest|best|top)\b[^.?!]{0,50}\bstocks?\s+to\s+buy\b|\bstocks?\s+to\s+buy\s+(?:right\s+now|now|today|this\s+(?:month|week|year))\b|\btoo\s+late\s+to\s+buy\b|\bworth\s+buying\b|\bwhy\s+[^.?!]{0,60}\bstock\s+is\s+(?:plunging|soaring|surging|sinking|jumping|tumbling)\b|\b(?:top|best)\s+\d{1,2}\s+(?:\w+\s+){0,2}?(?:stocks|shares)\b|\bmejor\s+compra\b|\brazones\s+para\s+(?:comprar|vender)\b|\bqué\s+acciones\s+comprar\b|\bes\s+momento\s+de\s+comprar\b|\b(?:bull|bear)\s+case\b|\bcaso\s+(?:alcista|bajista)\b|\b(?:screaming|no[-\s]?brainer|still)\s+(?:a\s+)?(?:buy|sell)\b|\b(?:is|remains|looks)\s+(?:still\s+)?(?:a\s+)?(?:screaming\s+|no[-\s]?brainer\s+)?(?:buy|sell|bargain)\b|\b(?:don'?t|do\s+not|never)\s+buy\b|\bavoid\b[^.?!]{0,40}\b(?:stock|shares)\b|\b(?:looks|seems|is)\s+(?:still\s+)?(?:expensive|cheap)\b|\bmore\s+room\s+to\s+run\b|\bwhy\b[^.?!]{0,60}\b(?:stock|shares)\b[^.?!]{0,40}\bcould\b|\boportunidad\s+de\s+compra\b|\bno\s+comprar\b|\bmust[- ](?:own|buy|have)\b[^.?!]{0,30}\bstock\b|\bcase\s+for\s+(?:owning|buying|selling|avoiding)\b|\b(?:buen\s+)?momento\s+para\s+(?:entrar|comprar|vender)\b|\bwhere\s+will\b[^.?!]{0,50}\bstock\s+be\s+in\b|\bqu[eé]\s+precio\s+tendr[aá]\b[^.?!]{0,40}\ben\s+\d+\s+a[ñn]os\b|\bpriced\s+for\s+perfection\b|\b(?:stretched|rich|full|demanding)\s+valuation\b|\bvaluation\s+(?:concern|risk|is\s+(?:stretched|rich|full))\b|\b(?:shares?|stock)\s+(?:is|are|looks?|seems?)\s+(?:still\s+)?(?:overpriced|underpriced|fully\s+valued|too\s+expensive|too\s+cheap|not\s+worth)\b|\bcase\s+(?:against|for)\s+(?:owning|buying|selling)\b|\bupside\s+(?:is\s+)?(?:limited|capped)\b|\brisk[/ ]reward\s+(?:is\s+)?(?:unattractive|poor|unfavorable|unfavourable)\b/i;
const RUMOR_HEADLINE = /\breportedly\b|\brumou?red\b|\brumou?rs?\b|\bspeculat(?:ion|ive)\b|\bse\s+rumorea\b|\brumores\s+de\b|\bespeculación\b|\baccording\s+to\s+(?:sources|people\s+familiar)\b|\bsources\s+(?:say|said|tell)\b|\bpeople\s+familiar\s+with\b|\bsegún\s+fuentes\b|\bis\s+said\s+to\s+be\b|\b(?:may|might|could)\s+(?:be\s+)?(?:considering|explore|weigh)\b|\bpodría\s+estar\s+considerando\b/i;

// Plataforma de opinión (espejo de news_relevance._OPINION_PLATFORM_SOURCE
// y _HARD_FACT_HEADLINE, #10635): la procedencia es parte del género; sin
// hecho duro declarado en el titular es opinión aunque no traiga veredicto
// explícito («momentum faces valuation questions», Seeking Alpha, salía
// crítica en la copia/muestra mientras la campana ya la contaba baja).
const OPINION_PLATFORM_SOURCE = /\b(?:seeking\s*alpha|motley\s*fool|fool\.com|simply\s*wall\s*st|gurufocus|zacks|24\/7\s*wall\s*st|investorplace|barchart)\b/i;
const HARD_FACT_HEADLINE = /\b(?:reports?|reported|beats?|miss(?:es|ed)?|tops?|presenta|publica)\b[^.?!]{0,40}\b(?:earnings|revenue|estimates|results|resultados|ingresos|beneficio)\b|\b(?:cuts?|raises?|lowers?|withdraws?|recorta|eleva|rebaja)\b[^.?!]{0,30}\b(?:guidance|outlook|forecast|previsiones|dividend|dividendo)\b|\b(?:announces?|agrees?|completes?|closes?|anuncia|acuerda|cierra|completa)\b[^.?!]{0,50}\b(?:acquisition|merger|buyback|dividend|contract|adquisici[oó]n|fusi[oó]n|recompra|dividendo|contrato)\b|\b(?:files?|filed|presents?)\b[^.?!]{0,30}\b(?:8-k|10-q|10-k|20-f|6-k)\b|\b(?:bankruptcy|quiebra|fraud\s+charges?|lawsuit|demanda|layoffs?|despidos|recall|resign\w*|dimite|dimisi[oó]n|fda\s+(?:approv\w+|reject\w+)|aprobaci[oó]n\s+de\s+la\s+fda)\b/i;

// Nota de analista (precio objetivo/rating): opinión profesional, no
// hecho de la empresa. Espejo de news_relevance.is_analyst_action_headline
// y de alert_triage._genre_cap: el productor ya capaba su materialidad
// (ANALYST_MAX_MATERIALITY=6, como el rumor), pero la severidad pintada
// la dejaba crítica porque «downgrade/price target cut» casa el lado
// adverso. Como mucho alta; el hecho duro en el mismo titular rescata.
const ANALYST_ACTION = /\b(?:price target|precio objetivo|target price)\b|\b(?:upgrades?|downgrades?|initiates?|reiterates?|maintains?)\b[^.?!]{0,60}\b(?:rating|coverage|overweight|underweight|outperform|underperform|neutral|buy|sell|hold)\b|\b(?:rating|coverage)\s+(?:upgrade|downgrade|initiated|reiterated)\b|\bPT\s+(?:raised|lowered|cut|hiked|trimmed)\b|\b(?:eleva|recorta|sube|baja|mantiene|reitera)\b[^.?!]{0,40}\b(?:precio objetivo|recomendaci[oó]n)\b|\banalysts?\s+(?:see|sees|expect|expects|forecast)\b[^.?!]{0,40}\b(?:upside|downside)\b|\blos analistas\s+(?:ven|esperan|prev[eé]n)\b[^.?!]{0,40}\b(?:potencial|recorrido)\b/i;
const ANALYST_ACTION_RESCUE = /\b(?:reports?|reported|beats?|miss(?:es|ed)?|tops?)\b[^.?!]{0,40}\b(?:earnings|revenue|estimates|expectations|results|resultados|ingresos)\b|\b(?:cuts?|raises?|lowers?|withdraws?|recorta|eleva|rebaja)\b[^.?!]{0,30}\b(?:guidance|outlook|forecast|previsiones)\b|\b(?:announces?|agrees?|completes?|anuncia|acuerda|cierra)\b[^.?!]{0,40}\b(?:acquisition|merger|buyback|dividend|adquisici[oó]n|fusi[oó]n|recompra|dividendo)\b|\b(?:lawsuit|antitrust|demanda|despidos|layoffs?)\b/i;

// Promocional/listicle/sponsored (espejo de
// news_relevance.is_promotional_noise, materialidad <=2 en Noticias):
// en la bandeja baja como la opinión, nunca crítica/alta/media que
// encabece. Sin este espejo la copia guardada pintaba «Crítica» un
// listicle que Noticias ya capaba a 2 y la campana contaba bajo.
const PROMOTIONAL_HEADLINE = /\b(?:top|best|\d{1,2})\s+(?:\w+\s+){0,2}(?:stocks|shares|etfs?|picks)\s+to\s+(?:buy|own|watch|hold|sell|avoid)\b|\b(?:dividend|growth|value|ai)\s+stocks\s+to\s+(?:buy|watch|own)\b|^\s*(?:dividend\s+|growth\s+|value\s+|ai\s+)?stocks\s+to\s+(?:buy|watch|own)\b|\btop\s+(?:analyst\s+)?picks\b|\banalysts?'?\s+top\s+picks\b|\bbuy\s+this\s+(?:stock\s+)?instead\b|\bmillionaire[- ]maker\b|\bretire\s+a\s+millionaire\b|\b(?:sponsored\s+content|paid\s+advertisement|advertorial|contenido\s+patrocinado|publicidad\s+pagada|mejores\s+acciones\s+para\s+comprar)\b|\bpassive\s+income\b|\bingresos\s+pasivos\b|\bget\s+rich\s+quick\b|\bhacerse\s+ric[oa]\s+r[aá]pido\b|\bstock\s+price\s+prediction\b|\bprice\s+prediction\s+for\b[^.?!]{0,40}\b20\d{2}\b|\bpredicci[oó]n\s+del\s+precio\b[^.?!]{0,40}\b20\d{2}\b|\bcomprar,?\s+vender\s+o\s+mantener\b|\bnext\s+(?:nvidia|apple|tesla|amazon|microsoft|meta|alphabet|google)\b|\bunder[- ]the[- ]radar\s+stock\b|\bmust[- ]buy\s+stock\b|\bhazte\s+(?:millonario|ric[oa])\b|\b(?:las|los)\s+\d{1,2}\s+(?:mejores|peores)\s+(?:acciones|valores|etfs?)\b|\bsi\s+(?:hubieras|hubieses)\s+invertido\b/i;

function capLow(severity: string): string {
  return severity === 'critical' || severity === 'high' || severity === 'medium' ? 'low' : severity;
}

function capMedium(severity: string): string {
  return severity === 'critical' || severity === 'high' ? 'medium' : severity;
}

function capHigh(severity: string): string {
  return severity === 'critical' ? 'high' : severity;
}

// Dirección manda sobre materialidad (espejo de
// alert_triage._direction_cap; auditoría 2026-12-15: desestimación
// favorable a UNH pintada «Crítica»): crítica es riesgo adverso de hoy,
// no «noticia importante». Positiva material como mucho alta; neutra
// como mucho media; mixta como mucho alta hasta confirmar el lado
// adverso; resolución favorable que cierra el riesgo (demanda
// desestimada, cargos retirados, investigación sin cargos) como mucho
// media, también sin dirección declarada si el titular es inequívoco.
const FAVORABLE_RESOLUTION = /\b(?:dismiss(?:es|ed|al)?|desestim\w*|charges? (?:dropped|dismissed)|drops? (?:the )?(?:charges?|case|lawsuit)|cleared of|acquitted|absuelt\w*|wins? (?:the )?(?:lawsuit|case|appeal|court relief)|gana (?:la )?(?:demanda|el juicio)|favorable (?:ruling|decision)|fallo favorable|sentencia favorable|investigation (?:closed|ends?) (?:with )?no (?:charges?|action)|no charges? (?:filed|brought)|sin cargos|archiva(?:da)? (?:la )?(?:causa|investigaci[oó]n|demanda))\b/i;

const LAWSUIT_ROUNDUP = /\b(?:sued|lawsuit|faces? (?:a )?suit)\b[^.]{0,120}\b(?:as|while)\b[^.]{0,90}\b(?:sued|lawsuit|faces? (?:a )?suit)\b/i;

// Dirección inferida del titular cuando el productor no la declaró:
// espejo de alert_triage._POSITIVE/_NEUTRAL/_ADVERSE_HEADLINE. Sin esto
// una copia guardada «crítica» de resultados por encima de lo previsto
// se pintaba Crítica en la lista aunque la campana la contara alta:
// positivo nunca crítica tampoco sin dirección declarada.
const POSITIVE_HEADLINE = /\b(?:beats?|tops?|exceeds?|surpass\w*)\b[^.]{0,40}\b(?:estimates?|expectations?|forecasts?|consensus)\b|\b(?:raises?|raised|hikes?|lifts?|boosts?|increases?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend|buyback)\b|\b(?:dividend (?:increase|hike|raise)|increases? (?:the )?dividend|raises? (?:the )?dividend)\b|\b(?:share buyback|buyback (?:program|programme|authorization)|repurchase program)\b|\b(?:upgrad\w+|price target (?:raised|increased|hiked))\b|\b(?:record (?:revenue|profit|earnings|sales)|all-time high (?:revenue|profit))\b|\b(?:supera|bate)\b[^.]{0,40}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b|\b(?:sube|eleva|mejora|aumenta)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b|\b(?:recompra de acciones|dividendo extraordinario|beneficio r[eé]cord|ingresos r[eé]cord)\b|\bmejora (?:su |la )?recomendaci[oó]n\b|\b(?:fda|regulator\w*|ema) (?:approv\w+|approval|clearance)\b|\bapprov\w+\b[^.]{0,30}\b(?:drug|treatment|therapy|device|vaccine)\b|\bwins?\b[^.]{0,30}\b(?:contract|deal|order|tender)\b|\b(?:profit|revenue|sales|earnings|income) (?:jumps?|surges?|soars?|rises?|grows?|climbs?)\b|\baprobaci[oó]n\b[^.]{0,30}\b(?:f[aá]rmaco|medicamento|tratamiento|vacuna)\b|\bgana\b[^.]{0,30}\b(?:contrato|concurso|licitaci[oó]n|pedido)\b|\b(?:beneficio|ingresos|ventas)\b[^.]{0,30}\b(?:crece\w*|sube\w*|aumenta\w*|se dispara\w*)\b/i;
const NEUTRAL_HEADLINE = /\b(?:in line with|meets?)\b[^.]{0,30}\b(?:estimates?|expectations?|forecasts?|consensus)\b|\b(?:reaffirms?|maintains?|keeps?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend)\b|\b(?:en l[ií]nea con|cumple)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b|\b(?:mantiene|confirma|reitera)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b|\bsin cambios en (?:las )?previsi[oó]n(?:es)?\b/i;
const ADVERSE_HEADLINE = /\b(?:miss(?:es|ed)?|falls? short of|below)\b[^.]{0,40}\b(?:estimates?|expectations?|forecasts?|consensus)\b|\b(?:cuts?|lowers?|reduces?|slashes?|withdraws?|suspends?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend)\b|\b(?:downgrad\w+|price target (?:cut|lowered|reduced))\b|\b(?:profit warning|warns? on (?:profit|earnings)|guidance cut)\b|\b(?:por debajo de|incumple)\b[^.]{0,40}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b|\b(?:recorta|rebaja|reduce|suspende|retira)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b|\b(?:aviso de beneficios|rebaja (?:su |la )?recomendaci[oó]n)\b|\b(?:fda|regulator\w*|ema) (?:reject\w+|denies|refus\w+)\b|\bloses?\b[^.]{0,30}\b(?:contract|deal|order|tender)\b|\b(?:profit|revenue|sales|earnings|income) (?:falls?|drops?|declines?|slumps?|shrinks?)\b|\bpierde\b[^.]{0,30}\b(?:contrato|concurso|licitaci[oó]n|pedido)\b|\b(?:beneficio|ingresos|ventas)\b[^.]{0,30}\b(?:cae\w*|baja\w*|retrocede\w*|se desploma\w*)\b|\b(?:resign\w*|dimite|dimisi[oó]n|fired|sacked|despid\w*|under investigation|investigation into|investigated for|investigada? por|acusad\w*|charged with|indicted|fraud charges?|delay(?:s|ed)?|retras\w*|recall|retirada)\b|\b(?:retira|withdraws?)\b[^.]{0,30}\b(?:producto|product)\b|\b(?:restricci[oó]n|prohibici[oó]n|sanci[oó]n|veto|embargo|restriction|prohibition|sanction|ban|export controls?)\b|\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|director general|fundador|presidente|consejero delegado)\b[^.]{0,40}\b(?:dies|died|death|muere|fallece)\b|\b(?:dies|died|muere|fallece)\b[^.]{0,40}\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|director general|fundador|presidente|consejero delegado)\b/i;

function headlineDirectionCap(headlineText: string): 'high' | 'medium' | null {
  if (!headlineText.trim()) return null;
  const positive = POSITIVE_HEADLINE.test(headlineText);
  const adverse = ADVERSE_HEADLINE.test(headlineText);
  if (positive && adverse) return 'high'; // mixto: se lee, no alarma
  if (positive) return 'high';
  if (adverse) return null;
  return NEUTRAL_HEADLINE.test(headlineText) ? 'medium' : null;
}

function directionCap(item: TriggeredGroupable, headlineText: string): 'high' | 'medium' | null {
  // Cualquier familia con dirección declarada (noticia, filing, tesis):
  // un hecho positivo nunca es «crítica» por materialidad. Los cruces de
  // precio conservan el criterio de la regla del usuario. Espejo de
  // alert_triage._direction_cap.
  if (triggeredFamily(item.alert_type) === 'price') return null;
  if (FAVORABLE_RESOLUTION.test(headlineText)) return 'medium';
  if (item.alert_type !== 'thesis_invalidation' && triggeredFamily(item.alert_type) === 'news' && LAWSUIT_ROUNDUP.test(headlineText)) return 'high';
  const rawDirection = (item.impactDirection ?? '').trim().toLowerCase();
  // Sinónimos de productores distintos (espejo de normalize_direction):
  // «bullish»/«favorable»/«alcista» también es positiva, nunca crítica.
  const direction = ({
    positivo: 'positive', positiva: 'positive', bullish: 'positive',
    favorable: 'positive', alcista: 'positive', up: 'positive',
    negativo: 'negative', negativa: 'negative', bearish: 'negative',
    adverse: 'negative', adverso: 'negative', bajista: 'negative', down: 'negative',
    neutro: 'neutral', neutra: 'neutral', mixto: 'mixed', mixta: 'mixed',
  } as Record<string, string>)[rawDirection] ?? rawDirection;
  // El tipo ya declara el lado adverso: la dirección neutra del evento no lo degrada.
  if (item.alert_type.toLowerCase() === 'news_potential_invalidation') return null;
  if (item.alert_type.toLowerCase() === 'news_material_positive' || direction === 'positive') return 'high';
  if (direction === 'neutral') return 'medium';
  if (direction === 'mixed') return 'high';
  if (direction === 'negative') return null;
  return headlineDirectionCap(headlineText);
}

/** Espejo de alert_triage._article_url: la portada del medio o un host
 *  local no verifican ningún titular concreto; crítica exige el
 *  documento/artículo, no solo un dominio enlazado. Sin esto la vista
 *  pintaba «Crítica» una copia que la campana contaba como alta. */
function isArticleUrl(value: string | null | undefined): boolean {
  if (!value?.trim()) return false;
  try {
    const url = new URL(value.trim());
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return false;
    const host = url.hostname.toLowerCase();
    if (!host || host === 'localhost' || host === '127.0.0.1'
      || host === '0.0.0.0' || host === '::1' || host.endsWith('.local')) return false;
    return Boolean(url.pathname.replace(/\/+$/, '') || url.search);
  } catch {
    return false;
  }
}

/** Titular atribuido a una fuente concreta, solo para el texto de revisión de Inicio.
 * No altera el mínimo de palabras, el triaje ni la alerta elegida. */
export function pendingReviewPublicHeadline(item: TriggeredGroupable): string | null {
  if (typeof item.publicSourceHeadline !== 'string') return null;
  const headline = item.publicSourceHeadline.trim();
  return headline && !GENERIC_HEADLINE.test(headline) && !looksEnglishTemplate(headline) && isArticleUrl(item.sourceUrl)
    ? headline : null;
}

/** Fecha afirmable del hecho, mismo orden que alert_triage._age
 *  (evento → disparo → creación): la primera que conste manda; si es
 *  ilegible o futura no hay urgencia afirmable y no encabeza. */
function hasValidDate(item: TriggeredGroupable, nowMs: number): boolean {
  const raw = item.eventDate ?? item.triggeredAt ?? item.createdAt;
  const at = Date.parse(raw ?? '');
  return Number.isFinite(at) && at <= nowMs;
}

const DAY_MS = 24 * 60 * 60 * 1000;

function capInfo(severity: string): string {
  return severity === 'info' ? severity : 'info';
}

/** Decaimiento por edad, espejo de alert_triage.effective_severity.
 *  Sin esto la copia que pinta Inicio/Alertas resucitaba como
 *  crítica/alta un hecho que la campana ya contaba como seguimiento:
 *  accionable solo en la última quincena; >30 días baja y >90 info.
 *  Sin fecha afirmable o con fecha futura tampoco hay urgencia. */
function ageCap(severity: string, item: TriggeredGroupable, nowMs: number): string {
  const raw = item.eventDate ?? item.triggeredAt ?? item.createdAt;
  const at = Date.parse(raw ?? '');
  if (!Number.isFinite(at) || at > nowMs) return capLow(severity);
  const ageMs = nowMs - at;
  if (ageMs > 90 * DAY_MS) return capInfo(severity);
  if (ageMs > 30 * DAY_MS) return capLow(severity);
  if (ageMs > 14 * DAY_MS) return capMedium(severity);
  return severity;
}

export function displaySeverity(item: TriggeredGroupable, nowMs: number = Date.now()): string {
  // Ya triada (reconocida, silenciada o descartada) no encabeza ni
  // etiqueta su grupo como crítica: el trabajo pendiente es lo abierto.
  if (item.status === 'resolved') return capMedium(item.severity);
  if (item.status === 'acknowledged' || item.status === 'snoozed') {
    return ageCap(capMedium(item.severity), item, nowMs);
  }
  const kind = item.alert_type.toLowerCase();
  if (OPPORTUNITY_PREFIXES.some((prefix) => kind.startsWith(prefix))) {
    return ageCap(capMedium(item.severity), item, nowMs);
  }
  if (SYSTEM_STATE_TYPES.has(kind)) {
    return ageCap(capMedium(item.severity), item, nowMs);
  }
  const headlineText = alertSourceHeadline(item) ?? item.eventHeadline ?? item.publicSourceHeadline ?? item.title ?? '';
  const cap = directionCap(item, headlineText);
  let capped = cap === 'medium' ? capMedium(item.severity)
    : cap === 'high' ? capHigh(item.severity) : item.severity;
  if (triggeredFamily(item.alert_type) === 'news' && !alertSourceForm(item)) {
    if (OPINION_LIST.test(headlineText) || PROMOTIONAL_HEADLINE.test(headlineText)
      || (OPINION_PLATFORM_SOURCE.test(item.sourceName ?? '') && !HARD_FACT_HEADLINE.test(headlineText))) capped = capLow(capped);
    else if (RUMOR_HEADLINE.test(headlineText)) capped = capHigh(capped);
    else if (ANALYST_ACTION.test(headlineText) && !ANALYST_ACTION_RESCUE.test(headlineText)) capped = capHigh(capped);
  }
  // Crítica sin lado adverso confirmado (espejo de
  // alert_triage.effective_severity): materialidad sin dirección no
  // es crítica; como mucho alta hasta confirmar el lado del hecho.
  const rawDirection = (item.impactDirection ?? '').trim().toLowerCase();
  const adverseDeclared = ['negative', 'negativo', 'negativa', 'bearish',
    'adverse', 'adverso', 'bajista', 'down'].includes(rawDirection);
  if (capped === 'critical' && kind !== 'thesis_invalidation' && kind !== 'news_potential_invalidation'
    && triggeredFamily(item.alert_type) === 'news' && !alertSourceForm(item)
    && !adverseDeclared && !ADVERSE_HEADLINE.test(headlineText)) {
    capped = 'high';
  }
  // Crítica solo con hecho material confirmado en el titular o filing
  // (espejo de la puerta de alert_triage.effective_severity, #10635, que
  // la vista no tenía): la materialidad por vocabulario del cuerpo y la
  // dirección negativa del productor convertían una opinión de valoración
  // («priced for perfection», 10-dic) en crítica pintada por encima del
  // cierre confirmado de una adquisición (18-dic, alta por positivo),
  // aunque la campana ya la contara alta/baja. Sin hecho declarado en el
  // titular es, como mucho, alta: se lee hoy, no alarma como riesgo.
  if (capped === 'critical' && triggeredFamily(item.alert_type) === 'news'
    && !alertSourceForm(item) && !MATERIAL_EVENT.test(headlineText)
    && !ADVERSE_HEADLINE.test(headlineText) && !POSITIVE_HEADLINE.test(headlineText)) {
    capped = 'high';
  }
  // thesis_invalidation es familia noticia para agrupar, plegar y la
  // puerta de titular: sin titular concreto y fuente no cuenta como
  // crítica/alta accionable, aunque la regla disparada acredite que
  // algo cambió (Inicio la enseñaba «sin titular» y no accionable
  // mientras la campana la contaba por revisar). Solo se exime del
  // cap por genérica/rutinaria, como en alert_triage.effective_severity.
  const family = triggeredFamily(item.alert_type);
  const selfEvidencing = family !== 'news';
  if (!selfEvidencing && kind !== 'thesis_invalidation'
    && (isGenericNews(headlineText) || isRoutineNews(headlineText))) {
    return ageCap(capMedium(capped), item, nowMs);
  }
  // Crítica/alta genérica de cualquier tipo (revisión de tesis, etc.) sin
  // titular verificable tampoco encabeza: misma regla que alert_triage.
  // Crítica/alta solo con fecha válida: titular + fuente + fecha, como
  // el triaje del servidor que alimenta la campana.
  const dated = hasValidDate(item, nowMs);
  if (selfEvidencing) {
    if ((capped === 'critical' || capped === 'high') && !dated) return ageCap('medium', item, nowMs);
    if ((capped === 'critical' || capped === 'high')
      && GENERIC_TITLE.test((item.title ?? '').trim())
      && !hasVerifiableHeadline(item)) return ageCap('medium', item, nowMs);
    return ageCap(capped, item, nowMs);
  }
  const headline = hasVerifiableHeadline(item);
  const declared = Boolean(item.sourceUrl?.trim() || item.sourceName?.trim());
  if (capped === 'critical') {
    if (headline && dated && isArticleUrl(item.sourceUrl)) return ageCap('critical', item, nowMs);
    return ageCap(headline && declared && dated ? 'high' : 'medium', item, nowMs);
  }
  if (capped === 'high' && !(headline && declared && dated)) return ageCap('medium', item, nowMs);
  return ageCap(capped, item, nowMs);
}

/**
 * Cuántas disparadas piden revisión de verdad: crítica/alta ya degradada
 * por evidencia y aún sin reconocer, descartar ni silenciar. Es el número
 * del badge de «Últimos disparos»: contar todas las filas (o todas las
 * reglas) es el ruido que la auditoría señaló.
 */
export function countActionableTriggered(alerts: TriggeredGroupable[], nowMs: number = Date.now()): number {
  return alerts.filter((item) => isActionable(item, nowMs)).length;
}

/** Máximo creíble visible por defecto: una lista de trabajo, no un volcado. */
export const TRIAGE_DEFAULT_MAX = 15;

export type TriggeredTriageView<T extends TriggeredGroupable> = {
  /** Lo que se pinta: accionables primero, agrupables por empresa/hecho. */
  visible: T[];
  /** Cuántas de las traídas quedan tras «ver el resto» (0 si se ve todo). */
  hiddenCount: number;
  /** Crítica/alta sin triar entre las traídas (misma definición que el badge). */
  actionableCount: number;
};

function isOpen(item: TriggeredGroupable): boolean {
  return item.status !== 'acknowledged' && item.status !== 'resolved' && item.status !== 'snoozed';
}

export function isActionable(item: TriggeredGroupable, nowMs: number = Date.now()): boolean {
  const severity = displaySeverity(item, nowMs);
  return (severity === 'critical' || severity === 'high') && isOpen(item);
}

/**
 * Banda de estado de la bandeja: abiertas accionables, abiertas resto,
 * reconocidas, silenciadas, cerradas. La comparten el orden plano
 * (comparePriorityAlerts) y el orden por grupos
 * (groupTriggeredAlerts): si agrupar la ignoraba, una reconocida
 * pesada encabezaba sobre una abierta ligera en Inicio y en la
 * bandeja agrupada, contra el orden que declara la UI y el que
 * ordena el servidor.
 */
export function priorityBand(item: TriggeredGroupable, nowMs: number = Date.now()): number {
  return isOpen(item)
    ? (isActionable(item, nowMs) ? 0 : 1)
    : item.status === 'acknowledged' ? 2
      : item.status === 'snoozed' ? 3 : 4;
}

/**
 * Orden determinista único de la cola prioritaria, el mismo de la
 * bandeja del servidor (_ordered_inbox): banda de estado, severidad
 * pintada (crítica primero, sea de quien sea), ámbito de cartera
 * (a igual severidad, posiciones/generales antes que los valores
 * que no tienes), peso, disparo más reciente e id como desempate
 * total. El reloj viaja explícito: con Date.now() dentro de
 * cada comparación, la misma cola podía ordenarse distinto entre
 * Inicio y la bandeja al cruzar un cap por edad.
 */
export function comparePriorityAlerts(
  a: TriggeredGroupable,
  b: TriggeredGroupable,
  nowMs: number = Date.now(),
): number {
  const at = (item: TriggeredGroupable) =>
    Date.parse(item.triggeredAt ?? item.createdAt) || 0;
  return priorityBand(a, nowMs) - priorityBand(b, nowMs)
    || severityRank(displaySeverity(a, nowMs)) - severityRank(displaySeverity(b, nowMs))
    || alertPortfolioScope(a) - alertPortfolioScope(b)
    || portfolioWeight(b) - portfolioWeight(a)
    || at(b) - at(a)
    || b.id - a.id;
}

/** La cola de Inicio en el orden de la bandeja, sin mutar la entrada. */
export function sortPriorityAlerts<T extends TriggeredGroupable>(
  alerts: T[],
  nowMs: number = Date.now(),
): T[] {
  return [...alerts].sort((a, b) => comparePriorityAlerts(a, b, nowMs));
}

/**
 * Vista por defecto de «Últimos disparos» (auditoría 2026-12-14: 4.559
 * abiertas, 14 críticas y 264 altas; pintar todo lo traído mezclaba lo
 * accionable con medium/low/info ya decaídas y con lo ya descartado).
 * Por defecto solo lo accionable —crítica/alta con evidencia y sin
 * triar, la misma definición que cuenta el badge de la campana—,
 * ordenado por severidad y disparo reciente, con un máximo creíble
 * visible. Sin nada accionable se enseñan las 5 sin cerrar más
 * recientes para no dejar la sección muda. El resto no se borra ni se
 * resuelve: queda tras «ver el resto» (`showAll`), y `hiddenCount`
 * dice cuántas de las traídas se están plegando, sin fingir que son
 * todas las abiertas del sistema.
 */
export function triageTriggeredView<T extends TriggeredGroupable>(
  alerts: T[],
  showAll = false,
  nowMs: number = Date.now(),
): TriggeredTriageView<T> {
  // Mismo orden determinista que la bandeja del servidor
  // (comparePriorityAlerts): severidad, ámbito de cartera y peso.
  const sorted = sortPriorityAlerts(alerts, nowMs);
  const actionableCount = sorted.filter((item) => isActionable(item, nowMs)).length;
  if (showAll) return { visible: sorted, hiddenCount: 0, actionableCount };
  const actionable = sorted.filter((item) => isActionable(item, nowMs));
  const visible = actionable.length > 0
    ? actionable.slice(0, TRIAGE_DEFAULT_MAX)
    : sorted.filter((item) => item.status !== 'resolved').slice(0, 5);
  return { visible, hiddenCount: sorted.length - visible.length, actionableCount };
}

export type TriggeredGroup<T extends TriggeredGroupable> = {
  key: string;
  /** Ticker del contexto, o null para grupos por tipo. */
  ticker: string | null;
  alertType: string;
  /** Severidad más alta del grupo: critical | high | medium | low. */
  severity: string;
  /** Cuántas alertas de cada severidad hay en el grupo: la cabecera dice
   *  «Crítica ×1» en vez de etiquetar todo el grupo como crítico cuando
   *  solo una lo es (743 reglas, todo «crítica», auditoría 2026-12-14). */
  severityCounts: Record<string, number>;
  /** Peso (%) en tus posiciones; 0 si el valor no está en cartera. */
  portfolioWeightPct: number;
  items: T[];
};

const SEVERITY_RANK: Record<string, number> = {
  critical: 0, high: 1, medium: 2, low: 3, info: 4,
};

export function severityRank(severity: string): number {
  return SEVERITY_RANK[severity] ?? 2;
}

export type TriggeredDedupable = TriggeredGroupable & {
  title: string;
  sourceUrl: string | null;
  eventForm: string | null;
  eventDate: string | null;
  /** Copias ya plegadas por el servidor en este representante. */
  groupedCount?: number;
};

/** Compatibilidad con respuestas antiguas. /ix?doc=... identifica un
 * documento concreto de la SEC: se quita la campaña, nunca el documento. */
/** Identidad de empresa para dedup: ticker primero, como en el servidor.
 *  Dos filas Company del mismo ticker (o una con companyId y otra solo
 *  con ticker, copias ASTS de ingestas distintas) son la misma empresa;
 *  con companyId primero nunca plegaban. Sin ticker manda companyId, para
 *  no plegar dos emisores sin ticker sobre el mismo documento. */
// Sufijos de bolsa frecuentes (espejo de alert_triage._EXCHANGE_SUFFIXES):
// SAN y SAN.MC son la misma empresa; sin esto el mismo hecho con distinto
// sufijo no plegaba y ocupaba dos grupos. BRK.B no se toca («B» no es
// sufijo de bolsa de esta lista).
const EXCHANGE_SUFFIXES = new Set([
  'MC', 'L', 'DE', 'PA', 'AS', 'MI', 'SW', 'VI', 'BR', 'LS', 'IR',
  'HE', 'OL', 'ST', 'CO', 'TO', 'AX', 'HK', 'T', 'KS', 'SA', 'MX',
  'BA', 'SN', 'F', 'BE', 'MU', 'SG', 'DU', 'HA', 'PR', 'WA', 'AT',
]);

function companyIdentity(item: TriggeredGroupable): string {
  const ticker = item.ticker?.trim().toUpperCase().replace(/^\$/, '') ?? '';
  if (ticker) {
    const dot = ticker.lastIndexOf('.');
    if (dot > 0 && EXCHANGE_SUFFIXES.has(ticker.slice(dot + 1))) {
      return ticker.slice(0, dot);
    }
    return ticker;
  }
  return String(item.companyId ?? '');
}

/** Opinión/lista sin filing que lo corrobore: el mismo artículo menciona
 *  a varias empresas y no es un hecho por ticker. Espejo del pliegue
 *  editorial de alert_triage.dedup_keys. */
function isOpinionList(item: TriggeredDedupable): boolean {
  if (triggeredFamily(item.alert_type) !== 'news' || alertSourceForm(item)) return false;
  const headlineText = alertSourceHeadline(item) ?? item.eventHeadline
    ?? item.publicSourceHeadline ?? '';
  return OPINION_LIST.test(headlineText) || PROMOTIONAL_HEADLINE.test(headlineText);
}

function documentKey(item: TriggeredDedupable): string | null {
  if (!item.sourceUrl) return null;
  try {
    const url = new URL(item.sourceUrl);
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    const query = url.searchParams;
    for (const key of [...query.keys()]) {
      if (/^(?:utm_|(?:gclid|fbclid|msclkid)$)/i.test(key)) query.delete(key);
    }
    query.sort();
    // Nunca plegar dos condiciones de precio o una valoración por
    // compartir ficha. Un mismo documento (empresa + URL canónica)
    // disparado como noticia, insider, filing o invalidación de tesis
    // es UN hecho también entre familias (espejo de alert_triage):
    // partir la identidad por familia contaba el mismo Form 4/8-K dos
    // o tres veces. El resto conserva su tipo.
    const family = triggeredFamily(item.alert_type);
    const documentFamily = family === 'news' || family === 'insider' || family === 'filing'
      ? 'document' : item.alert_type.toLowerCase();
    // Espejo de alert_triage._canonical_url: www y la edición /amp del
    // mismo artículo no son otro hecho, y la identidad documental no se
    // parte por eventForm/eventDate (una copia con fecha y otra sin ella
    // duplicaban el mismo aviso en Inicio; el documento SEC concreto ya
    // viaja en la query ?doc=, que sí se conserva).
    const host = url.host.replace(/^www\./, '');
    const path = url.pathname.replace(/\/+$/, '').replace(/\/amp$/i, '');
    return JSON.stringify([
      isOpinionList(item) ? '' : companyIdentity(item), host,
      documentFamily, path, query.toString(),
    ]);
  } catch {
    return null;
  }
}

/** Un documento por empresa. A igualdad se conserva el orden del motor;
 * ni una copia resuelta ni una sin evidencia ocultan una activa más útil. */
function headlineDayKey(item: TriggeredDedupable): string | null {
  // Sindicación: mismo titular normalizado, empresa y día, aunque cada
  // medio enlace su copia. Espejo de alert_triage.dedup_key.
  if (triggeredFamily(item.alert_type) !== 'news') return null;
  if (item.alert_type === 'news_potential_invalidation' || item.alert_type === 'news_material_positive') return null;
  const raw = alertSourceHeadline(item) ?? item.eventHeadline ?? item.publicSourceHeadline ?? '';
  // Espejo de alert_triage.normalize_headline: prefijo de ticker y sufijo
  // « - Medio» se quitan ANTES de tokenizar; después ya no hay guiones que
  // reconocer y la copia sindicada («… - Reuters») no plegaba con la
  // original.
  const withoutSuffix = raw.trim()
    .replace(/^\$?[A-Z][A-Z0-9.\-]{0,9}\s*[:\-–]\s+/, '')
    .replace(/\s+-\s+[^-]{2,60}$/, '');
  const normalized = withoutSuffix.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  // Espejo de alert_triage._dedup_headline: el ticker como token suelto
  // («Apple (AAPL) recorta…») es etiqueta del feed, no parte del hecho;
  // solo tickers de un token (BRK.B tokeniza «brk b» y no se toca).
  const ticker = companyIdentity(item).toLowerCase();
  const headline = /^[a-z]{2,}$/.test(ticker)
    ? normalized.split(' ').filter((token) => token !== ticker).join(' ')
    : normalized;
  if (headline.split(' ').filter(Boolean).length < 4) return null;
  const at = Date.parse(item.eventDate ?? item.triggeredAt ?? item.createdAt);
  if (!Number.isFinite(at)) return null;
  const day = new Date(at).toISOString().slice(0, 10);
  return JSON.stringify([
    isOpinionList(item) ? '' : companyIdentity(item),
    'news-headline-day', headline, day,
  ]);
}

/** Identidad de estado que se sustituye a sí mismo, o null si es un
 *  hecho. Nivel sin empresa no se adivina; periódico/recordatorio/
 *  sistema sin empresa se pliega por tipo (digest global, una cola). */
function stateKey(item: TriggeredDedupable): string | null {
  const kind = item.alert_type.toLowerCase();
  if (STATE_LEVEL_PREFIXES.some((prefix) => kind.startsWith(prefix))) {
    const company = companyIdentity(item);
    return company ? JSON.stringify(['state', company, kind]) : null;
  }
  if (PERIODIC_STATE_TYPES.has(kind) || SYSTEM_STATE_TYPES.has(kind)
    || REMINDER_STATE_PREFIXES.some((prefix) => kind.startsWith(prefix))) {
    return JSON.stringify(['state', companyIdentity(item), kind]);
  }
  return null;
}

/** Titular/fecha/ticker de la alerta como evento de noticia, para el
 *  mismo criterio de reescritura que agrupa Noticias (sameStoryRewrite)
 *  y su espejo de servidor (alert_triage._same_story_rewrite). */
function alertStoryEvent(item: TriggeredDedupable) {
  return {
    title: alertSourceHeadline(item) ?? item.eventHeadline
      ?? item.publicSourceHeadline ?? null,
    ticker: item.ticker,
    source: item.sourceName ?? null,
    date: item.eventDate ?? item.triggeredAt ?? item.createdAt,
  };
}

const DIRECTIONAL_REVIEWS = new Set([
  'news_potential_invalidation', 'news_material_positive',
]);

/** Impacto de la historia agrupada, espejo de alert_triage._cluster_impact
 *  y de news._cluster_served_fields: solo contribuyen las copias del
 *  mejor género presente y positivo + negativo es «mixed», no el signo
 *  de la copia representante. Sin esto Inicio pintaba «Crítica» la
 *  historia que Noticias servía «Mixto». */
function clusterImpactDirection<T extends TriggeredDedupable>(
  members: T[],
): string | null {
  const news = members.filter(
    (member) => triggeredFamily(member.alert_type) === 'news');
  if (news.length < 2) return null;
  const tierOf = (member: T) => newsGenreTier(alertStoryEvent(member).title);
  const best = Math.min(...news.map(tierOf));
  const directions = new Set(news
    .filter((member) => tierOf(member) === best)
    .map((member) => (member.impactDirection ?? '').trim().toLowerCase())
    .filter((direction) => ['positive', 'negative', 'mixed'].includes(direction)));
  if (directions.has('mixed')
    || (directions.has('positive') && directions.has('negative'))) {
    return 'mixed';
  }
  return directions.size === 1 ? [...directions][0] : null;
}

export function dedupeTriggeredAlerts<T extends TriggeredDedupable>(alerts: T[]): T[] {
  const seen = new Map<string, number>();
  const result: T[] = [];
  // Copias originales por representante: la reescritura en cadena casa
  // contra cualquier miembro absorbido, no solo contra el ganador, y
  // el impacto de la historia se calcula sobre todas.
  const members: T[][] = [];
  // Ids ya contados por representante: repetir la misma fila (muestra +
  // bandeja) no es una copia más del hecho; plegar otra fila sí, y se
  // declara en groupedCount para que la tarjeta lo enseñe («N copias
  // del mismo hecho, agrupadas») también fuera de la bandeja exacta,
  // donde el servidor ya lo trae. Plegar en silencio era dedup invisible.
  const countedIds: Set<number>[] = [];
  for (const item of alerts) {
    const id = `id:${item.id}`;
    const doc = documentKey(item);
    const headline = headlineDayKey(item);
    const state = stateKey(item);
    let index = seen.get(id) ?? (state ? seen.get(state) : undefined)
      ?? (doc ? seen.get(doc) : undefined)
      ?? (headline ? seen.get(headline) : undefined);
    if (index === undefined && triggeredFamily(item.alert_type) === 'news'
      && companyIdentity(item)) {
      // Misma historia reescrita por otro medio (URL y titular
      // propios): la identidad exacta no la encontraba y cada copia
      // era una tarjeta con su severidad. Mismo ámbito que el
      // servidor: misma empresa, 48 h, y dos revisiones direccionales
      // opuestas siguen siendo decisiones distintas.
      const event = alertStoryEvent(item);
      const at = Date.parse(event.date ?? '');
      if (event.title && Number.isFinite(at)) {
        const found = members.findIndex((group) => group.some((member) => {
          if (triggeredFamily(member.alert_type) !== 'news'
            || companyIdentity(member) !== companyIdentity(item)) return false;
          const types = new Set([
            item.alert_type.toLowerCase(), member.alert_type.toLowerCase(),
          ]);
          if (types.size === 2
            && [...types].every((type) => DIRECTIONAL_REVIEWS.has(type))) {
            return false;
          }
          const memberEvent = alertStoryEvent(member);
          const memberAt = Date.parse(memberEvent.date ?? '');
          return Boolean(memberEvent.title) && Number.isFinite(memberAt)
            && Math.abs(at - memberAt) <= 48 * 60 * 60 * 1000
            && sameStoryRewrite(memberEvent, event);
        }));
        if (found >= 0) index = found;
      }
    }
    seen.set(id, index ?? result.length);
    if (state) seen.set(state, index ?? result.length);
    if (doc) seen.set(doc, index ?? result.length);
    if (headline) seen.set(headline, index ?? result.length);
    if (index === undefined) {
      result.push(item);
      countedIds.push(new Set([item.id]));
      members.push([item]);
      continue;
    }
    const previous = result[index];
    const isNewCopy = !countedIds[index].has(item.id);
    countedIds[index].add(item.id);
    if (isNewCopy) members[index].push(item);
    const groupedCount = isNewCopy
      ? (previous.groupedCount ?? 0) + 1 + (item.groupedCount ?? 0)
      : Math.max(previous.groupedCount ?? 0, item.groupedCount ?? 0);
    // Estado: manda la lectura más reciente, no la severidad histórica
    // ni una copia abierta vieja si la vigente ya se reconoció.
    const at = (entry: T) => Date.parse(entry.triggeredAt ?? entry.createdAt) || 0;
    const winner = state && stateKey(previous) === state
      ? (at(item) > at(previous) || (at(item) === at(previous) && item.id > previous.id)
        ? item : previous)
      : isOpen(item) !== isOpen(previous)
        ? (isOpen(item) ? item : previous)
        : severityRank(displaySeverity(item)) < severityRank(displaySeverity(previous))
          ? item : previous;
    // El representante conserva el mayor peso declarado entre las copias:
    // si ganaba la copia sin peso, el hecho perdía su priorización por
    // cartera al plegarse.
    const weight = Math.max(portfolioWeight(previous), portfolioWeight(item));
    const impact = clusterImpactDirection(members[index]);
    result[index] = {
      ...winner,
      ...(weight > 0 ? { portfolioWeightPct: weight } : {}),
      ...(groupedCount > 0 ? { groupedCount } : {}),
      ...(impact ? { impactDirection: impact } : {}),
    };
  }
  return result;
}

/**
 * La alerta que encabeza «Qué ha cambiado» es el head de la cola de la
 * bandeja (alertInboxQueue): mismo criterio, mismo orden y mismo
 * titular que la primera fila de /alerts y que la primera tarjeta de
 * la cola de Inicio, que lo incluye en vez de excluirlo. Con avisos
 * en las últimas 24 h el titular pertenece a ese conjunto (mismo
 * orden de cola, restringido a la ventana): antes una crítica de
 * hace días encabezaba junto al «N en 24 h» de otros avisos y el
 * titular no era ninguno de los contados (re-test 2026-12-18). Sin
 * avisos de 24 h cae al head de la cola, fechado y sin conteo. Sin
 * titular verificable también encabeza si es el head de su pool: se
 * pinta pendiente de revisión, como en la bandeja, y no pide
 * decisión (la fila lo declara). Un aviso con reloj adelantado no
 * encabeza el resumen de hoy ni entra en el recuento de 24 h; sin
 * triggeredAt no se afirma la hora del suceso.
 */
export function pickTodayTriggeredAlert<T extends TriggeredGroupable>(
  alerts: T[],
  nowMs: number,
): { item: T | null; recentCount: number } {
  const eligible = alerts.filter(({ triggeredAt }) => {
    const at = Date.parse(triggeredAt ?? '');
    return !Number.isFinite(at) || at <= nowMs;
  });
  const recent = eligible.filter(({ triggeredAt }) =>
    Date.parse(triggeredAt ?? '') >= nowMs - 24 * 60 * 60 * 1000);
  // Head de la cola en el orden que pinta la bandeja (grupos por
  // empresa/familia aplanados), no el primero que trajo la muestra ni
  // el más reciente de 24 h; con recientes, el pool es el conjunto
  // contado y el titular es uno de ellos.
  const pool = recent.length > 0 ? recent : eligible;
  const item = groupTriggeredAlerts(sortPriorityAlerts(pool, nowMs), nowMs)[0]?.items[0] ?? null;
  return {
    item,
    recentCount: new Set(recent.map((entry) => entry.id)).size,
  };
}

export function groupTriggeredAlerts<T extends TriggeredGroupable>(
  alerts: T[],
  nowMs: number = Date.now(),
): TriggeredGroup<T>[] {
  const groups = new Map<string, TriggeredGroup<T>>();
  for (const item of alerts) {
    const ticker = item.ticker?.trim().toUpperCase() || null;
    const family = triggeredFamily(item.alert_type);
    const key = ticker ? `ticker:${companyIdentity(item)}:${family}` : `type:${item.alert_type}`;
    let group = groups.get(key);
    if (!group) {
      group = {
        key, ticker, alertType: family,
        severity: displaySeverity(item, nowMs), severityCounts: {},
        portfolioWeightPct: portfolioWeight(item), items: [],
      };
      groups.set(key, group);
    }
    const shown = displaySeverity(item, nowMs);
    if (severityRank(shown) < severityRank(group.severity)) {
      group.severity = shown;
    }
    group.severityCounts[shown] = (group.severityCounts[shown] ?? 0) + 1;
    group.portfolioWeightPct = Math.max(group.portfolioWeightPct, portfolioWeight(item));
    group.items.push(item);
  }
  const latest = (group: TriggeredGroup<T>) => Math.max(
    ...group.items.map((item) => Date.parse(item.triggeredAt ?? item.createdAt) || 0),
  );
  // Dentro del grupo manda el triaje, no el orden del motor: primero lo que
  // pide revision (sin reconocer, severidad pintada mas alta, severidad
  // original como desempate —una alta capada a media por falta de titular
  // sigue antes que una media—, mas reciente); reconocidas, silenciadas y
  // resueltas bajan en ese orden. Sin esto una resuelta podia encabezar
  // su empresa y enterrar la critica abierta.
  const statusRank = (item: T): number =>
    item.status === 'resolved' ? 3
      : item.status === 'snoozed' ? 2
        : item.status === 'acknowledged' ? 1
          : 0;
  for (const group of groups.values()) {
    group.items.sort((a, b) =>
      statusRank(a) - statusRank(b)
      || severityRank(displaySeverity(a, nowMs)) - severityRank(displaySeverity(b, nowMs))
      || severityRank(a.severity) - severityRank(b.severity)
      // A igual estado y severidad manda el peso, como declara la UI:
      // en grupos por tipo (sin ticker) conviven empresas distintas y
      // la fecha sola ponía la posición ligera sobre la pesada.
      || portfolioWeight(b) - portfolioWeight(a)
      || (Date.parse(b.triggeredAt ?? b.createdAt) || 0) - (Date.parse(a.triggeredAt ?? a.createdAt) || 0)
      || b.id - a.id);
  }
  // Banda de estado del head del grupo primero (la misma del servidor
  // y de comparePriorityAlerts): sin ella, agrupar reordenaba la
  // página a otro criterio y una reconocida/resuelta pesada
  // encabezaba sobre lo abierto por revisar. Dentro de la banda,
  // severidad del grupo primero (un grupo con una crítica va delante
  // de cualquier grupo solo alta, aunque la alta sea de tu mayor
  // posición); a igual severidad, ámbito de cartera
  // (posiciones/generales antes que fuera de cartera), peso y luego
  // lo más reciente: el criterio declarado en la UI. Sin posición el
  // peso es 0 y manda la fecha entre las que no tienes.
  // A igualdad total manda la primera aparición en la entrada (orden
  // del servidor en la bandeja, orden prioritario en Inicio): el
  // desempate alfabético por clave cambiaba el head de la bandeja
  // frente al orden del servidor.
  const groupScope = (group: TriggeredGroup<T>) => alertPortfolioScope({
    ...group.items[0], portfolioWeightPct: group.portfolioWeightPct,
  });
  return [...groups.values()].sort((a, b) =>
    priorityBand(a.items[0], nowMs) - priorityBand(b.items[0], nowMs)
    || severityRank(a.severity) - severityRank(b.severity)
    || groupScope(a) - groupScope(b)
    || b.portfolioWeightPct - a.portfolioWeightPct
    || latest(b) - latest(a));
}

/**
 * Cola canónica de alertas, la misma en Inicio y en la bandeja:
 * copias del mismo hecho plegadas (dedupeTriggeredAlerts, como la
 * vista previa de /alerts; la página exacta ya viene plegada del
 * servidor con groupedCount), orden prioritario del servidor
 * (sortPriorityAlerts) y agrupación por empresa/familia aplanada
 * (groupTriggeredAlerts, el orden en que la bandeja pinta sus
 * tarjetas). Sin filtro de publicabilidad ni de titular: una noticia
 * sin titular verificable ni enlace que encabeza la bandeja también
 * encabeza Inicio, pendiente de revisión, en vez de desaparecer y
 * dejar otra cola. El head de esta lista es el titular de «Qué ha
 * cambiado» (pickTodayTriggeredAlert) y la primera tarjeta de la
 * cola de Inicio lo incluye; el contador que la acompaña es el
 * canónico compartido (pendingReviewCount en lib/alerts/badge.ts).
 * Un solo reloj explícito para severidad pintada, orden y grupos:
 * con Date.now() por pieza, la misma cola podía ordenarse distinto
 * entre superficies al cruzar un cap por edad.
 */
export function alertInboxQueue<T extends TriggeredDedupable>(
  alerts: T[],
  nowMs: number = Date.now(),
  limit?: number,
): T[] {
  const queue = groupTriggeredAlerts(
    sortPriorityAlerts(dedupeTriggeredAlerts(alerts), nowMs),
    nowMs,
  ).flatMap((group) => group.items);
  return limit === undefined ? queue : queue.slice(0, Math.max(0, limit));
}
