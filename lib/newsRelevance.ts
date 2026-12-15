/**
 * Titulares sin compañía asociada («Mercado general») solo se muestran si hablan
 * de mercados, economía o empresas. Los proveedores gratuitos mezclan noticias
 * de consumo o sucesos (crianza, helicópteros...) bajo la categoría "general".
 * Es una lista de términos explícita y determinista; no clasifica con un modelo.
 */
const FINANCE_TERMS = [
    'stock', 'stocks', 'share', 'shares', 'market', 'markets', 'wall street', 'nasdaq', 'dow', 's&p',
    'earnings', 'revenue', 'profit', 'guidance', 'ipo', 'dividend', 'buyback', 'merger', 'acquisition',
    'fed', 'federal reserve', 'interest rate', 'rates', 'inflation', 'cpi', 'jobs report', 'payrolls', 'gdp',
    'treasury', 'yield', 'bond', 'dollar', 'euro', 'oil', 'crude', 'gold', 'bitcoin', 'crypto',
    'tariff', 'recession', 'economy', 'economic', 'bank', 'investor', 'investors', 'etf', 'fund',
    'ceo', 'sec ', 'antitrust', 'chip', 'semiconductor', 'ai ', 'tesla', 'nvidia', 'apple', 'microsoft',
    'amazon', 'google', 'alphabet', 'meta ', 'bolsa', 'acciones', 'mercado', 'inflación', 'tipos de interés',
    'resultados', 'beneficio', 'ibex', 'bce',
];

const FINANCE_PATTERN = new RegExp(
    FINANCE_TERMS.map((term) => {
        const escaped = term.replace(/[.*+?^${}()|[\]\\&]/g, '\\$&');
        return /^[a-z]/i.test(term) ? `\\b${escaped.trim()}\\b` : escaped;
    }).join('|'),
    'i',
);

/**
 * Titulares de carrera o consumo que pueden citar a un CEO o hablar de dinero
 * sin ser noticias de mercado. Solo se descartan si el titular y el resumen no
 * traen una señal de mercado fuerte; así «Parenting coach explains inflation»
 * entra y «No te hagas imprescindible en el trabajo» no.
 */
const LIFESTYLE_HEADLINE = /\b(career (?:advice|expert|coach|change|pivot|tips)|indispensable at work|work-life balance|job interview|r[eé]sum[eé]|salary negotiation|red carpet|alfombra roja|dating|relationship advice|wellness tips)\b/i;
// «shares tips» (comparte consejos) no es señal de mercado: shares solo
// con movimiento/precio, como en el espejo backend.
const STRONG_MARKET_SIGNAL = /\b(stocks?|share price|shares (?:rise|rose|fall|fell|drop\w*|jump\w*|slide|gain\w*)|earnings|revenue|profits?|guidance|ipo|dividends?|buybacks?|mergers?|acquisitions?|fed|federal reserve|interest rates?|inflation|cpi|payrolls|gdp|treasury|yields?|bonds?|oil|crude|gold|bitcoin|crypto|tariffs?|recession|economy|economic|antitrust|semiconductors?|nasdaq|dow|s&p|ibex|bolsa|acciones|resultados|beneficio)\b/i;

// Ruido no financiero aunque el proveedor lo asocie a una empresa en cartera
// (auditoría 2026-12-15: lifestyle/suceso encabezando «Para ti», reseña de
// videojuego en la ficha de MSFT). La asociación NO salta este gate: solo
// entra si hay señal financiera fuerte en titular o resumen.
const NONFINANCIAL_NOISE = /\b(review|rese[ñn]a|gameplay|walkthrough)\b[^.]{0,80}\b(game|videojuego|videogame|xbox|playstation|nintendo|dlc|trailer|tr[aá]iler|episode|episodio|season|temporada|movie|film|pel[ií]cula|series|serie|restaurant|restaurante|hotel|book|libro|album|[aá]lbum|concert|concierto)\b|\b(game|videojuego|xbox|playstation|nintendo)\b[^.]{0,80}\b(review|rese[ñn]a|gameplay|walkthrough|trailer|tr[aá]iler|dlc|skin)\b|\b(best|mejores)\s+(?:\w+\s+){0,3}(?:games|videojuegos)\b|\b(parenting|crianza|horoscope|hor[oó]scopo|recipe|receta|diet|dieta|fashion|moda|celebrity|famos[oa]s?|wedding|boda|divorce|divorcio|gift guide|gu[ií]a de regalos|red carpet|alfombra roja|dating|relationship advice|wellness tips)\b|\b(dies|died|killed|dead|death|shooting|shot|murder\w*|crash\w*|accident|fire|flood|earthquake|hurricane|tragedy|victims?|injured|hospitali[sz]ed|stabbing|robbery|burglary|kidnapping|overdose|suicide|drowning|missing person|muere|muri[oó]|fallece|falleci[oó]|asesin\w*|tiroteo|accidente|incendio|inundaci[oó]n|terremoto|hurac[aá]n|tragedia|v[ií]ctimas?|heridos?|atraco|robo|secuestro|sobredosis|suicidio|ahogamiento|desaparecid[oa])\b/i;
// En el resumen solo rescata un hecho material específico; el boilerplate
// genérico del agregador («shares», «analyst», «quarter») no rescata ruido.
const MATERIAL_SUMMARY_SIGNAL = /\b(earnings|revenue|sales|profit|loss|guidance|dividend|buyback|units sold|subscribers?|market share|acquisition|merger|takeover|layoffs?|job cuts|lawsuit|antitrust|regulat\w*|investigat\w*|fine|recall|production|plant|factory|supply|shutdown|halt\w*|outage|breach|hack\w*|fed|federal reserve|inflation|interest rates?|resultados|ingresos|ventas|beneficio|dividendo|suscriptores|adquisici[oó]n|fusi[oó]n|despidos|demanda|multa|investigaci[oó]n|producci[oó]n|f[aá]brica|suministro|parada|brecha|regulaci[oó]n|inflaci[oó]n)\b/i;
// Deporte/tiempo/lotería/consumo, como el espejo backend: su propio
// vocabulario activaba el rescate («weather forecast», «Black Friday
// sales»); solo rescata un hecho duro de resultados/operación.
const CONSUMER_NOISE = /\b(wins?|won|beats?|defeats?|gana|gan[oó]|vence|venci[oó])\b[^.]{0,40}\b(championship|match|game|final|league|cup|partido|t[ií]tulo|liga|copa)\b|\b(scores?|scored|marca|marc[oó])\b[^.]{0,30}\b(goal|hat-trick|gol|goles)\b|\bweather forecast\b|\bpron[oó]stico del tiempo\b|\bprevisi[oó]n meteorol[oó]gica\b|\b(lottery|powerball|mega millions|euromillones)\b[^.]{0,40}\b(numbers?|jackpot|winner|ticket|n[uú]meros?|premio|ganador)\b|\bwinning (lottery )?numbers\b|\bn[uú]meros ganadores\b|\bloter[ií]a\b[^.]{0,40}\b(n[uú]meros?|premio|ganador|gordo)\b|\bbest (black friday |cyber monday )?deals\b|\bdeals on\b|\b\d{1,2}% off\b|\bdiscounts? on\b|\bcheap flights\b|\bflight deals\b|\bhotel deals\b|\bvuelos baratos\b|\bofertas de (vuelos|viajes|hoteles)\b|\bdescuentos en\b|\brebajas de\b|\b(home|house|apartment) for sale\b|\bhouse tour\b|\b(piso|casa|vivienda) en venta\b/i;
const HARD_MATERIAL_SIGNAL = /\b(earnings|revenue|profit|guidance|dividend|buyback|acquisition|merger|layoffs?|lawsuit|antitrust|recall|production|shutdown|outage|resultados|ingresos|beneficio|dividendo|adquisici[oó]n|fusi[oó]n|despidos|demanda|producci[oó]n|parada)\b/i;
const EXECUTIVE_SUBJECT = /\b(ceo|chief executive|founder|chair(?:man|woman)?|president|director general|fundador|presidente|consejero delegado)\b/i;
const TRAGEDY_NOISE = /\b(dies|died|killed|dead|death|shooting|murder\w*|crash\w*|accident|fire|flood|tragedy|muere|muri[oó]|fallece|falleci[oó]|asesin\w*|tiroteo|accidente|incendio|tragedia)\b/i;

export function isFinanciallyRelevant(article: { headline?: string; summary?: string; related?: string | null }): boolean {
    const headline = article.headline ?? '';
    const summary = article.summary ?? '';
    if (CONSUMER_NOISE.test(`${headline} ${summary}`)
        && !HARD_MATERIAL_SIGNAL.test(`${headline} ${summary}`)) return false;
    const rescued = STRONG_MARKET_SIGNAL.test(headline) || MATERIAL_SUMMARY_SIGNAL.test(summary);
    // El directivo solo rescata el suceso (su muerte sí es material);
    // no rescata la boda/receta del CEO, como en el espejo backend.
    const executiveTragedy = EXECUTIVE_SUBJECT.test(headline) && TRAGEDY_NOISE.test(headline);
    if (NONFINANCIAL_NOISE.test(`${headline} ${summary}`)
        && !rescued
        && !executiveTragedy) return false;
    // Lifestyle/carrera tampoco entra por asociación: antes `related`
    // retornaba antes de este gate y «career advice» de una empresa en
    // cartera encabezaba «Para ti».
    if (LIFESTYLE_HEADLINE.test(headline) && !rescued) return false;
    if (article.related?.trim()) return true;
    // Lifestyle advice can mention money or a CEO without being market news.
    if (/\b(parenting|parenting coach|raise (?:kids|children)|raising (?:kids|children)|toddler|crianza)\b/i.test(headline)
        && !/\b(earnings|stocks?|share price|inflation|revenue|bolsa|acciones|resultados)\b/i.test(headline)) return false;
    return FINANCE_PATTERN.test(`${headline} ${summary}`);
}
