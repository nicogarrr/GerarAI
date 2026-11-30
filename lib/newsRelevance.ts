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
const LIFESTYLE_HEADLINE = /\b(career (?:advice|expert|coach|change|pivot|tips)|indispensable at work|work-life balance|job interview|r[eé]sum[eé]|salary negotiation)\b/i;
const STRONG_MARKET_SIGNAL = /\b(stocks?|shares?|share price|markets?|earnings|revenue|profits?|guidance|ipo|dividends?|buybacks?|mergers?|acquisitions?|fed|federal reserve|interest rates?|inflation|cpi|payrolls|gdp|treasury|yields?|bonds?|oil|crude|gold|bitcoin|crypto|tariffs?|recession|economy|economic|banks?|etf|funds?|antitrust|semiconductors?|nasdaq|dow|s&p|ibex|bolsa|acciones|mercado|resultados|beneficio)\b/i;

export function isFinanciallyRelevant(article: { headline?: string; summary?: string; related?: string | null }): boolean {
    if (article.related?.trim()) return true;
    const headline = article.headline ?? '';
    const summary = article.summary ?? '';
    // Lifestyle advice can mention money or a CEO without being market news.
    if (/\b(parenting|parenting coach|raise (?:kids|children)|raising (?:kids|children)|toddler|crianza)\b/i.test(headline)
        && !/\b(earnings|stocks?|share price|inflation|revenue|bolsa|acciones|resultados)\b/i.test(headline)) return false;
    if (LIFESTYLE_HEADLINE.test(headline) && !STRONG_MARKET_SIGNAL.test(`${headline} ${summary}`)) return false;
    return FINANCE_PATTERN.test(`${headline} ${summary}`);
}
