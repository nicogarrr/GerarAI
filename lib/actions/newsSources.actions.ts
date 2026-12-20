/**
 * Multiple news sources with automatic fallback
 * Similar to dataSources but specifically for news aggregation
 */

'use server';

import { cachedFetch } from '@/lib/cache/memoryTTL';
import { getFinnhubNewsCandidates } from '@/lib/news/finnhub-only-news';
import { isFinanciallyRelevant } from '@/lib/newsRelevance';
import { selectNewsArticles } from '@/lib/news-display';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { NewsSource } from '@/lib/types/vendorSources';

/* Ítems de cada proveedor de noticias: frontera externa sin esquema; todo
 * opcional y con fallback en el mapa. */
interface AlphaVantageFeedItem {
    time_published?: string;
    url?: string;
    title?: string;
    summary?: string;
    source?: string;
    banner_image?: string;
}

interface NewsApiArticle {
    publishedAt?: string;
    url?: string;
    title?: string;
    description?: string;
    content?: string;
    source?: { name?: string };
    urlToImage?: string;
}

interface MarketauxArticle {
    published_at?: string;
    uuid?: string;
    title?: string;
    description?: string;
    snippet?: string;
    source?: string;
    url?: string;
    image_url?: string;
}

export type { NewsSource };

/**
 * Bases que también son palabras corrientes (en inglés o español): un
 * titular con «on», «all» o «cat» no cita a ON Semiconductor, Allstate
 * ni Caterpillar. Para estas (y para bases de 1-2 letras) solo vale la
 * cita inequívoca con «$» ($ON, $A); el resto exige el símbolo en
 * mayúsculas tal cual ($ASTS o ASTS), no una palabra en minúsculas que
 * coincide al pasar el texto a mayúsculas.
 */
const AMBIGUOUS_TICKER_BASES = new Set([
    'AI', 'ALL', 'ARE', 'BE', 'BEST', 'BIG', 'CAN', 'CARE', 'CASH', 'CAT',
    'DO', 'FAST', 'FOR', 'GET', 'GO', 'GOLD', 'GOOD', 'HAS', 'HER', 'HIM',
    'HIS', 'HOME', 'HOPE', 'HOW', 'IT', 'ITS', 'KEY', 'LIFE', 'LOVE', 'LOW',
    'NEW', 'NEXT', 'NOT', 'NOW', 'ON', 'ONE', 'OPEN', 'OUR', 'OUT', 'OWN',
    'PLAY', 'PLUS', 'REAL', 'SEE', 'SHE', 'SO', 'THE', 'TOO', 'TRUE', 'TWO',
    'UP', 'USE', 'WAY', 'WHO', 'WHY', 'WIN', 'WORK', 'YES', 'YOU',
]);

function mentionIndex(text: string, base: string): number {
    const escaped = base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const cashtag = new RegExp(`(?<![A-Za-z0-9])\\$${escaped}(?![A-Za-z0-9])`, 'i').exec(text);
    if (cashtag) return cashtag.index;
    if (base.length <= 2 || AMBIGUOUS_TICKER_BASES.has(base)) return -1;
    const bare = new RegExp(`(?<![A-Za-z0-9])${escaped}(?![A-Za-z0-9])`).exec(text);
    return bare ? bare.index : -1;
}

/**
 * Ticker relacionado honesto: el símbolo que el titular/resumen cita,
 * no el primero de la lista. Antes todo artículo de Alpha
 * Vantage/NewsAPI/Marketaux salía etiquetado como cartera[0] aunque
 * tratara de otra empresa o del mercado general, y la jerarquía por
 * símbolo no podía repartir. Sin cita, general ('').
 *
 * Manda la cita más temprana del titular (y solo si el titular no cita
 * a nadie, la del resumen): el orden de la cartera no convierte a una
 * empresa citada de pasada en la principal de la noticia.
 */
function relatedSymbol(symbols: string[] | undefined, headline: string, summary: string): string {
    const candidates = (symbols ?? [])
        .map((symbol) => symbol.trim().toUpperCase())
        .filter(Boolean)
        .map((clean) => ({ clean, base: clean.split('.')[0] }))
        .filter(({ base }) => Boolean(base));
    for (const text of [headline, summary]) {
        let best: { clean: string; index: number } | null = null;
        for (const { clean, base } of candidates) {
            const index = mentionIndex(text, base);
            if (index >= 0 && (!best || index < best.index)) best = { clean, index };
        }
        if (best) return best.clean;
    }
    return '';
}

/** Candidatos por proveedor antes de deduplicar/seleccionar: cortar a
 *  maxArticles en cada fuente dejaba que sus duplicados ocuparan la
 *  lista y la empresa menos cubierta ni llegaba a candidata. */
const candidateLimit = (maxArticles: number) => Math.max(maxArticles, maxArticles * 3);

/**
 * Fetch news from Finnhub: misma lógica que el fallback de getNews,
 * compartida en lib/news/finnhub-only-news. El filtro de relevancia de las
 * generales vive ahora en la fuente (el agregador lo seguía aplicando al
 * final, así que el resultado es el mismo).
 */
async function getNewsFinnhub(symbols?: string[], maxArticles = 6): Promise<MarketNewsArticle[]> {
    try {
        return await getFinnhubNewsCandidates(symbols, maxArticles);
    } catch (err) {
        console.error('Finnhub news error:', err);
        return [];
    }
}

/**
 * Fetch news from Alpha Vantage
 */
async function getNewsAlphaVantage(symbols?: string[], maxArticles = 6): Promise<MarketNewsArticle[]> {
    try {
        const apiKey = process.env.ALPHA_VANTAGE_API_KEY;
        if (!apiKey) return [];

        const topics = symbols && symbols.length > 0
            ? `&tickers=${symbols.slice(0, 10).join(',')}`
            : '&topics=financial_markets';

        const url = `https://www.alphavantage.co/query?function=NEWS_SENTIMENT${topics}&apikey=${apiKey}&limit=50`;

        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 10000);

        const response = await fetch(url, {
            next: { revalidate: 60 },
            signal: controller.signal,
        });

        clearTimeout(timeoutId);

        if (!response.ok) return [];

        const data = await response.json();

        if (!data.feed || !Array.isArray(data.feed)) return [];

        const articles: MarketNewsArticle[] = data.feed
            .slice(0, candidateLimit(maxArticles))
            .map((item: AlphaVantageFeedItem, idx: number) => {
                const timestamp = new Date(item.time_published ?? '').getTime() / 1000;
                // Use hash of URL for shorter, safer IDs
                const urlHash = item.url ? item.url.split('/').pop()?.slice(0, 20) || idx : idx;
                return {
                    id: `av-${urlHash}-${idx}`,
                    headline: item.title || '',
                    summary: item.summary || '',
                    source: item.source?.trim() || '',
                    url: item.url || '',
                    image: item.banner_image || '',
                    datetime: timestamp,
                    related: relatedSymbol(symbols, item.title || '', item.summary || ''),
                    category: 'general',
                };
            })
            .filter((art: MarketNewsArticle) => art.headline && art.url);

        return articles;
    } catch (err) {
        console.error('Alpha Vantage news error:', err);
        return [];
    }
}

/**
 * Fetch news from NewsAPI.org
 */
async function getNewsFromNewsAPI(symbols?: string[], maxArticles = 6): Promise<MarketNewsArticle[]> {
    try {
        const apiKey = process.env.NEWSAPI_KEY;
        if (!apiKey) return [];

        // Build query - if symbols provided, search for them; otherwise use business/finance
        const query = symbols && symbols.length > 0
            ? symbols.slice(0, 10).map((s) => s.split('.')[0]).join(' OR ')
            : 'stock market OR finance OR trading';

        const url = `https://newsapi.org/v2/everything?q=${encodeURIComponent(query)}&language=en&sortBy=publishedAt&pageSize=${candidateLimit(maxArticles)}&apiKey=${apiKey}`;

        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 10000);

        const response = await fetch(url, {
            next: { revalidate: 60 },
            signal: controller.signal,
        });

        clearTimeout(timeoutId);

        if (!response.ok) return [];

        const data = await response.json();

        if (!data.articles || !Array.isArray(data.articles)) return [];

        const articles: MarketNewsArticle[] = data.articles
            .slice(0, candidateLimit(maxArticles))
            .map((item: NewsApiArticle, idx: number) => {
                const timestamp = new Date(item.publishedAt ?? '').getTime() / 1000;
                // Use hash of URL for shorter, safer IDs
                const urlHash = item.url ? item.url.split('/').pop()?.slice(0, 20) || idx : idx;
                return {
                    id: `newsapi-${urlHash}-${idx}`,
                    headline: item.title || '',
                    summary: item.description || item.content || '',
                    source: item.source?.name?.trim() || '',
                    url: item.url || '',
                    image: item.urlToImage || '',
                    datetime: timestamp,
                    related: relatedSymbol(symbols, item.title || '', item.description || item.content || ''),
                    category: 'general',
                };
            })
            .filter((art: MarketNewsArticle) => art.headline && art.url);

        return articles;
    } catch (err) {
        console.error('NewsAPI error:', err);
        return [];
    }
}

/**
 * Fetch news from Marketaux
 */
async function getNewsMarketaux(symbols?: string[], maxArticles = 6): Promise<MarketNewsArticle[]> {
    try {
        const apiKey = process.env.MARKETAUX_API_KEY;
        if (!apiKey) return [];

        const symbolsParam = symbols && symbols.length > 0
            ? `&symbols=${symbols.slice(0, 10).join(',')}`
            : '';

        const url = `https://api.marketaux.com/v1/news/all?filter_entities=true${symbolsParam}&language=en&limit=${candidateLimit(maxArticles)}&api_token=${apiKey}`;

        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 10000);

        const response = await fetch(url, {
            next: { revalidate: 60 },
            signal: controller.signal,
        });

        clearTimeout(timeoutId);

        if (!response.ok) return [];

        const data = await response.json();

        if (!data.data || !Array.isArray(data.data)) return [];

        const articles: MarketNewsArticle[] = data.data
            .slice(0, candidateLimit(maxArticles))
            .map((item: MarketauxArticle, idx: number) => {
                const timestamp = new Date(item.published_at ?? '').getTime() / 1000;
                // Use UUID from API as it's already a unique identifier
                return {
                    id: `marketaux-${item.uuid || idx}`,
                    headline: item.title || '',
                    summary: item.description || item.snippet || '',
                    source: item.source?.trim() || '',
                    url: item.url || '',
                    image: item.image_url || '',
                    datetime: timestamp,
                    related: relatedSymbol(symbols, item.title || '', item.description || item.snippet || ''),
                    category: 'general',
                };
            })
            .filter((art: MarketNewsArticle) => art.headline && art.url);

        return articles;
    } catch (err) {
        console.error('Marketaux news error:', err);
        return [];
    }
}

const NEWS_CACHE_TTL_SECONDS = 60;
const NEWS_CACHE_STALE_SECONDS = 120;

function newsCacheKey(symbols: string[] | undefined, maxArticles: number): string {
    const normalized = Array.from(
        new Set((symbols ?? []).map((s) => s.trim().toUpperCase()).filter(Boolean)),
    ).sort();
    return `news:fallback:${maxArticles}:${normalized.join(',')}`;
}

/**
 * Get news with automatic fallback across multiple sources
 * Aggregates news from all available sources and returns the most recent
 */
export async function getNewsWithFallback(symbols?: string[], maxArticles = 6): Promise<MarketNewsArticle[]> {
    await requireAuthenticatedUser();
    return cachedFetch(
        newsCacheKey(symbols, maxArticles),
        async () => {
            const allNews: MarketNewsArticle[] = [];

            // Try to fetch from all available sources in parallel for speed
            const sources = [
                getNewsFinnhub(symbols, maxArticles),
                getNewsAlphaVantage(symbols, maxArticles),
                getNewsFromNewsAPI(symbols, maxArticles),
                getNewsMarketaux(symbols, maxArticles),
            ];

            const results = await Promise.allSettled(sources);

            // Aggregate all successful results
            results.forEach((result) => {
                if (result.status === 'fulfilled' && Array.isArray(result.value)) {
                    allNews.push(...result.value);
                }
            });

            // If no news from any source, return empty
            if (allNews.length === 0) {
                return [];
            }

            // Dedupe transitivo (URL canónica, titular, contenido y reescritura
            // anclada al ticker) y jerarquía por símbolo ANTES de cortar: la
            // dedupe solo por URL exacta dejaba la misma historia de cada
            // agregador ocupando los huecos, y el corte por fecha dejaba fuera
            // a la empresa menos cubierta de la cartera («Hoy» sin cartera).
            const relevant = allNews.filter((article) => article.url && isFinanciallyRelevant(article));
            return selectNewsArticles(relevant, symbols, maxArticles);
        },
        NEWS_CACHE_TTL_SECONDS,
        {
            staleSeconds: NEWS_CACHE_STALE_SECONDS,
            validate: (items) => items.length > 0,
        },
    );
}

/**
 * Get company-specific news with fallback
 */
export async function getCompanyNewsWithFallback(symbol: string, maxArticles = 20): Promise<MarketNewsArticle[]> {
    await requireAuthenticatedUser();
    return getNewsWithFallback([symbol], maxArticles);
}
