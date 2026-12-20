'use server';

import { mergeSpanishListings, searchSpanishListings } from '@/lib/market/spanish-search';
import { searchSecUniverse } from '@/lib/market/sec-universe-search';
import { classifyFichaCoverage, EXCHANGE_LABEL_BY_SUFFIX } from '@/lib/market/search-coverage';
import { withFetchDeadline } from '@/lib/upstream/fetch-deadline';

import { exactSymbolFirst, marketPriority, onePerIssuer, relevantSearchResults } from '@/lib/market/search-results';
import { rankSearchResults } from '@/lib/search/rank-search-results';
import { getFinnhubOnlyNews } from '@/lib/news/finnhub-only-news';
import { POPULAR_STOCK_SYMBOLS } from '@/lib/constants';
import type { PopularStocksResult } from '@/lib/popular-stocks-loader';
import { foldSearchQuery } from '@/lib/search-query';
import { cache } from 'react';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import { createNegativeCache } from '@/lib/cache/negative-cache';
import { isTransientHttpStatus, isTransientUpstreamError } from '@/lib/market/upstream-transient';
import { classifyQuoteKind, mapBackendYahooQuote, sanitizeFinnhubQuote, type ProviderQuotePayload, type SanitizedQuote } from '@/lib/market/quote-freshness';

import { env } from '@/lib/env';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchIdentityHeaders } from '@/lib/auth/research-identity';
// fetchJSON vive fuera del 'use server' a proposito: exportarlo aqui lo
// convertiria en un Server Action invocable por HTTP con una URL arbitraria
// (SSRF). Ver lib/upstream/finnhub.ts.
import { fetchJSON } from '@/lib/upstream/finnhub';
import { exchangeDisplayName } from '@/lib/exchangeName';

const FINNHUB_BASE_URL = env.FINNHUB_BASE_URL;

export type FinnhubCandles = { retryAt?: number; emptyWindow?: true; source?: string; /** Divisa de la misma respuesta del proveedor (solo la trae el backend/Yahoo). */ currency?: string; s: 'ok' | 'no_data'; c: number[]; t: number[]; o: (number | null)[]; h: (number | null)[]; l: (number | null)[]; v: (number | null)[] };

// Caché del último dato bueno de velas por (símbolo, resolución, rango
// agrupado como en el backend): si la cadena Finnhub->backend falla en un
// pico de carga, la ficha muestra las velas recientes en vez de "Sin datos".
// 5-nov-2026: velas CHTR vacías con el backend respondiendo en 0,03-0,14 s
// [medido piloto] pero el host al 95 % CPU abortando la server action a los
// 8 s. TTL 6 h: dato diario con caducidad honesta, nunca un fósil.
const CANDLES_STALE_TTL_MS = 6 * 3600 * 1000;
// La misma caché sirve en fresco (hasta 15 min, el TTL que ya declara el
// backend): antes solo se consultaba tras fallar Finnhub Y el backend, así
// que el snapshot de la ficha y el gráfico remoto pedían las mismas velas
// dos veces seguidas, cada una pagando la cadena entera. En la primera
// visita (sin caché) esa estampida contra Yahoo dejaba el gráfico con
// 0 velas; la segunda visita ya salía de alguna caché caliente.
const CANDLES_FRESH_MAX_MS = 900_000;
const CANDLES_BACKEND_TIMEOUT_MS = 8_000;
// Reintento único con margen: el pico de carga alarga la cadena Next->backend
// por encima de los 8 s normales; el backend sano responde en <1 s.
const CANDLES_BACKEND_RETRY_TIMEOUT_MS = 20_000;
const CANDLES_STALE_CACHE_MAX = 256;
const staleCandlesCache = new Map<string, { at: number; payload: FinnhubCandles }>();
// Peticiones idénticas en vuelo comparten una sola cadena de proveedor:
// snapshot, gráfico y reintentos concurrentes no multiplican el golpeo.
const inflightCandles = new Map<string, Promise<FinnhubCandles>>();
// La pausa cubre los rangos del mismo listado para la misma identidad. Un
// 429 del backend puede ser por usuario: no se comparte con otros tenants.
const candleRetryUntil = new Map<string, number>();
const noCandles: FinnhubCandles = { s: 'no_data', c: [], t: [], o: [], h: [], l: [], v: [] };

function activeCandleRetry(key: string): number | undefined {
    const until = candleRetryUntil.get(key);
    if (until !== undefined && until <= Date.now()) {
        candleRetryUntil.delete(key);
        return undefined;
    }
    return until;
}

function rememberCandleRetry(key: string, until: number): number {
    const previous = activeCandleRetry(key);
    if (previous !== undefined) {
        // Dos rangos pueden estar ya en vuelo: respetar ambos plazos, sin
        // reiniciar un Retry-After que se acaba de leer de la memoria.
        const deadline = Math.max(previous, until);
        if (deadline !== previous) candleRetryUntil.set(key, deadline);
        return deadline;
    }
    if (candleRetryUntil.size >= CANDLES_STALE_CACHE_MAX) {
        const now = Date.now();
        for (const [oldKey, deadline] of candleRetryUntil) {
            if (deadline <= now) candleRetryUntil.delete(oldKey);
        }
        const oldest = candleRetryUntil.keys().next().value;
        if (candleRetryUntil.size >= CANDLES_STALE_CACHE_MAX && oldest !== undefined) candleRetryUntil.delete(oldest);
    }
    candleRetryUntil.set(key, until);
    return until;
}
// Un 403 de /stock/candle es del plan/clave para ese símbolo, no un fallo
// transitorio: recordarlo 1 h evita pagar la llamada a Finnhub (en serie,
// antes del backend que sí sirve las velas) en cada visita y cada rango.
const FINNHUB_CANDLES_FORBIDDEN_TTL_MS = 3600_000;
const finnhubCandlesForbiddenUntil = new Map<string, number>();

function candlesCacheKey(symbol: string, from: number, to: number, resolution: string): string {
    return `${symbol}|${resolution}|${Math.floor(from / 86400)}|${Math.floor(to / 3600)}`;
}

function rememberCandles(key: string, payload: FinnhubCandles, now: number): void {
    if (staleCandlesCache.size >= CANDLES_STALE_CACHE_MAX) staleCandlesCache.clear();
    staleCandlesCache.set(key, { at: now, payload });
}

/**
 * La clave agrupa la ventana (día/hora) y el backend devuelve la ventana
 * agrupada completa: cada llamador recibe solo las velas de SU ventana
 * exacta, nunca barras posteriores a su `to`.
 */
function filterCandlesToWindow(payload: FinnhubCandles, from: number, to: number): FinnhubCandles {
    if (!Array.isArray(payload.t) || !Array.isArray(payload.c)) return payload;
    const keep = payload.t.flatMap((stamp, index) => (stamp >= from && stamp <= to ? [index] : []));
    if (keep.length === payload.t.length) return payload;
    const pick = <T,>(values: T[] | undefined): (T | null)[] => keep.map((index) => values?.[index] ?? null);
    return {
        ...payload,
        t: keep.map((index) => payload.t[index]),
        c: keep.map((index) => payload.c[index]),
        o: pick(payload.o),
        h: pick(payload.h),
        l: pick(payload.l),
        v: pick(payload.v),
    };
}

function staleCandlesForWindow(cacheKey: string, from: number, to: number): FinnhubCandles | undefined {
    const stale = staleCandlesCache.get(cacheKey);
    if (stale && Date.now() - stale.at <= CANDLES_STALE_TTL_MS) {
        const filtered = filterCandlesToWindow(stale.payload, from, to);
        if (filtered.c.length) return filtered;
    }
}

function isFinnhubForbidden(error: unknown): boolean {
    const status = (error as { originalError?: { status?: unknown } } | null)?.originalError?.status;
    if (status === 403) return true;
    return error instanceof Error && /(^|[:\s])403(\s|$)/.test(error.message);
}

type BackendCandles = { payload: FinnhubCandles } | { retryAt: number } | { emptyWindow: true } | null;

function candlesRetryAt(header: string | null, now: number): number | null {
    const raw = header?.trim() ?? '';
    const httpDate = /^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} [A-Za-z]{3} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT$/;
    const deadline = /^[0-9]+$/.test(raw) ? now + Number(raw) * 1000 : httpDate.test(raw) ? Date.parse(raw) : NaN;
    return Number.isSafeInteger(deadline) && deadline > now ? deadline : null;
}

async function fetchBackendCandles(backendUrl: string, path: string, query: string, identityHeaders: HeadersInit, timeoutMs: number): Promise<BackendCandles> {
    try {
        const response = await fetch(`${backendUrl}${path}?${query}`, {
            headers: identityHeaders,
            signal: AbortSignal.timeout(timeoutMs),
        });
        if (response.status === 404) return { emptyWindow: true };
        if (response.status === 429 || response.status === 503) {
            const now = Date.now();
            const retryAt = candlesRetryAt(response.headers?.get('Retry-After') ?? null, now);
            if (retryAt !== null) return { retryAt };
            if (response.status === 429) return { retryAt: now + 60_000 };
        }
        if (!response.ok) return null;
        const data = await response.json();
        if (data && data.s === 'ok' && Array.isArray(data.c) && data.c.length) {
            return { payload: { ...data, source: data.source ?? 'Yahoo Finance' } };
        }
        return null;
    } catch {
        // Backend caído, timeout o abort: el llamador reintenta o sirve caché.
        return null;
    }
}

export async function getCandles(symbol: string, from: number, to: number, resolution: 'D' | 'W' | 'M' | '60' = 'D', revalidateSeconds = 1800): Promise<FinnhubCandles> {
    const user = await requireAuthenticatedUser();
    const cacheKey = candlesCacheKey(symbol, from, to, resolution);
    const pauseKey = JSON.stringify([user.id, symbol.trim().toUpperCase()]);
    const inflightKey = JSON.stringify([user.id, cacheKey]);
    const retryAt = activeCandleRetry(pauseKey);
    if (retryAt !== undefined) return { ...(staleCandlesForWindow(cacheKey, from, to) ?? noCandles), retryAt };
    // Horarias (1D/5D) en fresco solo 5 min: la vela en curso se mueve.
    const freshMs = Math.min(Math.max(revalidateSeconds, 0) * 1000, resolution === '60' ? 300_000 : CANDLES_FRESH_MAX_MS);
    const cached = staleCandlesCache.get(cacheKey);
    if (cached && freshMs > 0 && Date.now() - cached.at <= freshMs) {
        const filtered = filterCandlesToWindow(cached.payload, from, to);
        if (filtered.c.length) return filtered;
    }
    const inflight = inflightCandles.get(inflightKey);
    if (inflight) return filterCandlesToWindow(await inflight, from, to);
    const request = fetchCandles(symbol, from, to, resolution, revalidateSeconds, cacheKey, pauseKey);
    inflightCandles.set(inflightKey, request);
    try {
        return filterCandlesToWindow(await request, from, to);
    } finally {
        if (inflightCandles.get(inflightKey) === request) inflightCandles.delete(inflightKey);
    }
}

async function fetchCandles(symbol: string, from: number, to: number, resolution: 'D' | 'W' | 'M' | '60', revalidateSeconds: number, cacheKey: string, pauseKey: string): Promise<FinnhubCandles> {
    const token = env.FINNHUB_API_KEY;
    if (token && (finnhubCandlesForbiddenUntil.get(symbol) ?? 0) <= Date.now()) {
        const url = `${FINNHUB_BASE_URL}/stock/candle?symbol=${encodeURIComponent(symbol)}&resolution=${resolution}&from=${from}&to=${to}&token=${token}`;
        try {
            const result = await fetchJSON<FinnhubCandles>(url, revalidateSeconds);
            // fetchJSON puede retornar array vacío en caso de error, verificar si es un objeto válido
            if (!Array.isArray(result) && result && typeof result === 'object' && result.s === 'ok' && result.c?.length) {
                const payload = { ...result, source: 'Finnhub' };
                rememberCandles(cacheKey, payload, Date.now());
                return payload;
            }
        } catch (error) {
            // Si el plan no permite el recurso (403) u otro error, seguimos al
            // fallback; el 403 se recuerda por símbolo (ver arriba).
            if (isFinnhubForbidden(error)) {
                if (finnhubCandlesForbiddenUntil.size >= CANDLES_STALE_CACHE_MAX) finnhubCandlesForbiddenUntil.clear();
                finnhubCandlesForbiddenUntil.set(symbol, Date.now() + FINNHUB_CANDLES_FORBIDDEN_TTL_MS);
            }
        }
    }
    // Fallback al backend (Yahoo chart API): Finnhub free no sirve velas de
    // mercados no-US (IBEX .MC...) y en prod /stock/candle da 403 con la
    // clave actual [medido piloto 5-nov-2026], así que el gráfico depende
    // SIEMPRE de este camino. Un abort a los 8 s en un pico de carga no
    // puede dejar la ficha sin velas: un reintento con más margen y, si aun
    // así falla, el último dato bueno de las últimas 6 h.
    const backendUrl = process.env.FMP_BACKEND_URL;
    let unavailable: { retryAt: number } | { emptyWindow: true } | null = null;
    if (backendUrl) {
        const path = `/api/market/candles/${encodeURIComponent(symbol)}`;
        const query = `from=${from}&to=${to}&resolution=${resolution}`;
        const identityHeaders = await researchIdentityHeaders({ method: 'GET', path });
        const fetchUnlessPaused = (timeoutMs: number): Promise<BackendCandles> => {
            const retryAt = activeCandleRetry(pauseKey);
            return retryAt === undefined
                ? fetchBackendCandles(backendUrl, path, query, identityHeaders, timeoutMs)
                : Promise.resolve({ retryAt });
        };
        const first = await fetchUnlessPaused(CANDLES_BACKEND_TIMEOUT_MS);
        // No reintentar un 404 real ni una pausa descubierta por otro rango.
        const outcome = first ?? await fetchUnlessPaused(CANDLES_BACKEND_RETRY_TIMEOUT_MS);
        if (outcome && 'payload' in outcome) {
            rememberCandles(cacheKey, outcome.payload, Date.now());
            return outcome.payload;
        }
        unavailable = outcome;
    }
    const stale = staleCandlesForWindow(cacheKey, from, to);
    if (unavailable && 'retryAt' in unavailable) {
        return { ...(stale ?? noCandles), retryAt: rememberCandleRetry(pauseKey, unavailable.retryAt) };
    }
    return stale ?? (unavailable ? { ...noCandles, ...unavailable } : noCandles);
}

/** Respuesta de Finnhub `/stock/metric?metric=all`: las claves y su presencia varían por plan y mercado. */
export type FinnhubMetricsAll = { metric?: Record<string, number | string | null> };

/** Respuesta de Finnhub `/stock/price-target`. */
export type FinnhubPriceTarget = {
    symbol?: string;
    lastUpdated?: string;
    targetHigh?: number;
    targetLow?: number;
    targetMean?: number;
    targetMedian?: number;
    targetMode?: number;
};

export type FinnhubProfile2 = { ticker?: string; name?: string; exchange?: string; currency?: string; country?: string; ipo?: string; logo?: string; weburl?: string };
export const getProfile = cache(async (symbol: string): Promise<FinnhubProfile2 | null> => {
    await requireAuthenticatedUser();
    // Caché corta en memoria (60s) para llamadas en bucle (watchlist,
    // screener, market snapshot): el fetch interno ya revalida cada hora,
    // esta capa evita repetir el round-trip dentro de la ventana.
    return cachedFetch<FinnhubProfile2 | null>(
        `finnhub:profile:${symbol.trim().toUpperCase()}`,
        () => fetchProfile(symbol),
        60,
    );
});

async function fetchProfile(symbol: string): Promise<FinnhubProfile2 | null> {
    try {
        const token = env.FINNHUB_API_KEY;
        if (!token) return null;
        const url = `${FINNHUB_BASE_URL}/stock/profile2?symbol=${encodeURIComponent(symbol)}&token=${token}`;
        const result = await fetchJSON<FinnhubProfile2>(url, 3600);
        // fetchJSON puede retornar array vacío en caso de error, verificar si es un objeto válido
        if (Array.isArray(result) || result === null || result === undefined) {
            return null;
        }
        return result;
    } catch {
        return null;
    }
}

export async function getNews(symbols?: string[]): Promise<MarketNewsArticle[]> {
    await requireAuthenticatedUser();
    try {
        // Use new multi-source news aggregation for better coverage
        const { getNewsWithFallback } = await import('./newsSources.actions');
        const news = await getNewsWithFallback(symbols, 6);

        // If multi-source returns results, use them
        if (news && news.length > 0) {
            return news;
        }

        // Fallback a Finnhub directo: la misma lógica que la fuente Finnhub
        // del agregador multi-fuente (lib/news/finnhub-only-news).
        return await getFinnhubOnlyNews(symbols, 6);
    } catch (err) {
        console.error('getNews error:', err);
        throw new Error('Failed to fetch news');
    }
}

/**
 * Métricas de valoración (cap, PER) y nombre de perfil para LISTADOS.
 * La watchlist solo consumía metric + profile2 de getStockFinancialDataLight,
 * pero esa versión pedía además /quote (duplicada: la página ya llama a
 * getStockQuote) y /stock/price-target (sin uso): 2 llamadas Finnhub más
 * por símbolo y página, contra la cuota compartida del plan free.
 */
export async function getStockValuationBasics(symbol: string): Promise<{
    profile: FinnhubProfile2 | null;
    metrics: FinnhubMetricsAll;
} | null> {
    await requireAuthenticatedUser();
    try {
        const token = env.FINNHUB_API_KEY;
        if (!token) {
            return null;
        }
        const [profile, metrics] = await Promise.all([
            fetchJSON<FinnhubProfile2>(`${FINNHUB_BASE_URL}/stock/profile2?symbol=${encodeURIComponent(symbol)}&token=${token}`, 86400).catch(() => null),
            fetchJSON<FinnhubMetricsAll>(`${FINNHUB_BASE_URL}/stock/metric?symbol=${encodeURIComponent(symbol)}&metric=all&token=${token}`, 86400).catch(() => ({ metric: {} })),
        ]);
        return { profile, metrics };
    } catch {
        return null;
    }
}

export async function getStockFinancialDataLight(symbol: string): Promise<{
    quote: SanitizedQuote | null;
    profile: FinnhubProfile2 | null;
    metrics: FinnhubMetricsAll;
    priceTarget: FinnhubPriceTarget | null;
} | null> {
    await requireAuthenticatedUser();
    try {
        const token = env.FINNHUB_API_KEY;
        if (!token) {
            return null;
        }

        // Only fetch essential data - no news, events, peers etc.
        const [quote, profile, metrics, priceTarget] = await Promise.all([
            fetchJSON<ProviderQuotePayload>(`${FINNHUB_BASE_URL}/quote?symbol=${encodeURIComponent(symbol)}&token=${token}`, 60).then(sanitizeFinnhubQuote).catch(() => null), // F358: validada por timestamp
            fetchJSON<FinnhubProfile2>(`${FINNHUB_BASE_URL}/stock/profile2?symbol=${encodeURIComponent(symbol)}&token=${token}`, 86400).catch(() => null),
            fetchJSON<FinnhubMetricsAll>(`${FINNHUB_BASE_URL}/stock/metric?symbol=${encodeURIComponent(symbol)}&metric=all&token=${token}`, 86400).catch(() => ({ metric: {} })),
            fetchJSON<FinnhubPriceTarget>(`${FINNHUB_BASE_URL}/stock/price-target?symbol=${encodeURIComponent(symbol)}&token=${token}`, 86400).catch(() => null),
        ]);

        return { quote, profile, metrics, priceTarget };
    } catch {
        // Silently fail for light version
        return null;
    }
}


function exchangeFromDisplaySymbol(displaySymbol?: string): string | undefined {
    if (!displaySymbol) return undefined;
    const idx = displaySymbol.lastIndexOf('.');
    if (idx < 0) return 'US';
    const suffix = displaySymbol.slice(idx + 1).toUpperCase();
    // Sufijo desconocido: se muestra tal cual (el comentario del mapa ya lo
    // prometía, pero el `|| 'US'` del llamador lo convertía en «US» y
    // tickers como 300183.SZ o TMAS.JK salían etiquetados como EE. UU.).
    return EXCHANGE_LABEL_BY_SUFFIX[suffix] ?? suffix;
}

// Finnhub profile2 devuelve la bolsa en texto largo inglés
// («NASDAQ NMS - GLOBAL MARKET»); el buscador la muestra literal.
function normalizeExchangeLabel(exchange?: string): string | undefined {
    if (!exchange) return undefined;
    const up = exchange.toUpperCase();
    if (up.includes('NASDAQ')) return 'NASDAQ';
    if (up.includes('NYSE AMERICAN')) return 'NYSE American';
    if (up.includes('NYSE ARCA')) return 'NYSE Arca';
    if (up.includes('NEW YORK STOCK EXCHANGE')) return 'NYSE';
    if (up.includes('BATS') || up.includes('CBOE')) return 'Cboe';
    return exchange;
}

const searchStocksOrThrow = async (query?: string): Promise<StockWithWatchlistStatus[]> => {    await requireAuthenticatedUser();
    {
        const token = env.FINNHUB_API_KEY;
        if (!token) {
            // Finnhub is optional; the search command renders an explicit empty state.
            return [];
        }

        const trimmed = typeof query === 'string' ? foldSearchQuery(query) : '';

        let results: FinnhubSearchResult[] = [];

        if (!trimmed) {
            // Populares con estado honesto: 0/10 perfiles con clave
            // configurada es un fallo del proveedor, no "no hay acciones".
            const popular = await getPopularStocks();
            if (popular.status === 'error') {
                throw new Error('finnhub popular profiles unavailable');
            }
            return popular.stocks;
        } else {
            const url = `${FINNHUB_BASE_URL}/search?q=${encodeURIComponent(trimmed)}&token=${token}`;
            const data = await fetchJSON<FinnhubSearchResponse>(url, 1800, 3500);
            results = Array.isArray(data?.result) ? data.result : [];

            // Un ticker exacto con sufijo de bolsa ("SAN.MC") no matchea en el
            // search de Finnhub (el punto rompe el prefix matching), asi que
            // escribir el simbolo tal cual no devolvia nada y no se podian
            // anadir posiciones EU por ticker. Fallback: busca la parte base
            // ("SAN") y quedate con el resultado cuyo simbolo coincida
            // exactamente con lo pedido, anteponiendolo al resto.
            const upperQuery = trimmed.toUpperCase();
            const matchesExact = (r: FinnhubSearchResult): boolean =>
                (r.symbol || '').toUpperCase() === upperQuery ||
                (r.displaySymbol || '').toUpperCase() === upperQuery;
            if (upperQuery.includes('.') && !results.some(matchesExact)) {
                const base = upperQuery.slice(0, upperQuery.indexOf('.'));
                if (base) {
                    try {
                        const fbUrl = `${FINNHUB_BASE_URL}/search?q=${encodeURIComponent(base)}&token=${token}`;
                        const fbData = await fetchJSON<FinnhubSearchResponse>(fbUrl, 1800, 1000);
                        const fbResults = Array.isArray(fbData?.result) ? fbData.result : [];
                        const exact = fbResults.filter(matchesExact);
                        if (exact.length > 0) {
                            results = [...exact, ...results];
                        }
                    } catch {
                        // Fallback opcional: si falla, devolvemos lo que hubiera.
                    }
                }
            }
        }

        // Finnhub busca AMZ por símbolo y devuelve AMZ.DE/AMZ.F, pero omite
        // AMZN. Consulta acotada por el nombre REAL del primer listado (no se
        // inventa ningún alias): solo admite el mismo nombre normalizado y un
        // símbolo que empiece por la query. Beneficia a todos los buscadores.
        const prefix = trimmed.toUpperCase();
        if (/^[A-Z]{2,5}$/.test(prefix) && !results.some(r => !r.symbol.includes('.') && r.symbol.toUpperCase().startsWith(prefix))) {
            const listing = results.find(r => r.symbol.toUpperCase().startsWith(`${prefix}.`) && r.description);
            if (listing) {
                try {
                    const byName = await fetchJSON<FinnhubSearchResponse>(`${FINNHUB_BASE_URL}/search?q=${encodeURIComponent(listing.description)}&token=${token}`, 1800, 1000);
                    const foldName = (text: string) => foldSearchQuery(text).toUpperCase().replace(/[^A-Z0-9]/g, '');
                    const verified = (byName.result ?? []).filter(r => r.symbol.toUpperCase().startsWith(prefix) && foldName(r.description) === foldName(listing.description));
                    results = [...verified, ...results];
                } catch {
                    // Enriquecimiento opcional: conserva los listados originales.
                }
            }
        }

        // Ticker desnudo sin resultado exacto (ASTS): el search de Finnhub ordena
        // por nombre y puede no devolverlo; el perfil por simbolo es exacto.
        const bare = trimmed.toUpperCase();
        if (/^[A-Z][A-Z0-9-]{0,5}$/.test(bare) && !results.some((r) => (r.symbol || '').toUpperCase() === bare)) {
            try {
                const profile = await getProfile(bare);
                if (profile?.name) {
                    results = [{ symbol: bare, displaySymbol: bare, description: profile.name, type: 'Common Stock' } as FinnhubSearchResult, ...results];
                }
            } catch {
                // Fallback opcional.
            }
        }

        // A11 vivo: en consultas de ticker corto el difuso del proveedor
        // devuelve empresas que no contienen lo tecleado (BBGI/BBG/BAM/BAH
        // para «AAPL», NVDA primera para «DCA»); se descartan antes de
        // ordenar. Los rescates de arriba ya añadieron el ticker exacto
        // cuando existe, así que el filtro nunca lo elimina.
        const relevant = relevantSearchResults(results, trimmed);
        const ordered = marketPriority(onePerIssuer(exactSymbolFirst(relevant, trimmed), trimmed), trimmed);
        const mapped: StockWithWatchlistStatus[] = ordered
            .map((r) => {
                const upper = (r.symbol || '').toUpperCase();
                const name = r.description || upper;
                // displaySymbol es el ticker visible (SAN.MC), NO la bolsa:
                // solo se usa para derivar el mercado por sufijo. (El campo
                // `__exchange` que se leía aquí no lo escribía nadie.)
                const exchange = exchangeFromDisplaySymbol(r.displaySymbol as string | undefined) || 'US';
                const type = r.type || 'Stock';
                const item: StockWithWatchlistStatus = {
                    symbol: upper,
                    name,
                    exchange,
                    type,
                    isInWatchlist: false,
                };
                return item;
            })
            // Finnhub devuelve el mismo simbolo varias veces (AENA.MC x2): una sola entrada.
            .filter((item, index, all) => all.findIndex((other) => other.symbol === item.symbol) === index)
            .slice(0, 15);

        return mapped;
    }
};

export type SearchStocksResult =
    | { status: 'ok'; stocks: StockWithWatchlistStatus[] }
    | { status: 'error'; stocks: [] };

/** Búsqueda con ESTADO explícito (F215): con la cuota de Finnhub agotada el
 *  buscador global afirmaba "Sin resultados" para AAPL porque el error se
 *  tragaba y volvía como []. Aquí el fallo de proveedor/red es `error` y la
 *  UI lo dice en vez de mentir. */
/** Item del master propio (GET /api/companies/search). */
type MasterSearchItem = { ticker?: string; name?: string; exchange?: string; currency?: string; isin?: string | null };

/**
 * Busqueda en el master propio (backend), SIN cuota de proveedor: primera
 * fuente del buscador. Devuelve tickers canonicos (SAN, no SAN.MC) con
 * nombre/bolsa reales. Fallos -> []: el caller conserva la via Finnhub.
 */
async function searchMasterCompanies(query: string): Promise<StockWithWatchlistStatus[]> {
    const backendUrl = process.env.FMP_BACKEND_URL;
    const trimmed = foldSearchQuery(query);
    if (!backendUrl || !trimmed) return [];
    try {
        const path = '/api/companies/search';
        const identityHeaders = await researchIdentityHeaders({ method: 'GET', path });
        const response = await fetch(`${backendUrl}${path}?q=${encodeURIComponent(trimmed)}&limit=15`, {
            headers: identityHeaders,
            signal: AbortSignal.timeout(2500),
        });
        if (!response.ok) return [];
        const data = await response.json();
        const rows: MasterSearchItem[] = Array.isArray(data?.results) ? data.results : [];
        return rows
            .filter((r) => r?.ticker && r?.name)
            .map((r) => ({
                symbol: String(r.ticker).toUpperCase(),
                name: String(r.name),
                currency: r.currency ? String(r.currency).toUpperCase() : undefined,
                isin: r.isin ? String(r.isin).toUpperCase() : undefined,
                // El master guarda la bolsa en texto largo del proveedor
                // («NASDAQ NMS - GLOBAL MARKET»); la UI mostraba ese slug
                // crudo en ingles. exchangeDisplayName lo reduce al mercado
                // legible; sin mapeo conserva la cadena original (honesta)
                // y UNKNOWN/vacio queda como ausencia (''), no como dato.
                exchange: exchangeDisplayName(r.exchange) ?? '',
                type: 'Common Stock',
                isInWatchlist: false,
            }));
    } catch {
        return [];
    }
}

export const searchStocksWithStatus = cache(async (query?: string): Promise<SearchStocksResult> => {
    await requireAuthenticatedUser();
    // Unsupported search input is an empty query result, not provider failure.
    if (typeof query === 'string' && (query.length > 120 || /[<>\x00-\x1f]/.test(query))) {
        return { status: 'ok', stocks: [] };
    }
    // Clase de accion con barra («BRK/B», «BF/A»): el master y la ficha
    // usan punto (BRK.B); sin normalizar ninguna fuente local casaba y la
    // paleta ni ofrecia ir directo (la barra no es forma de ticker).
    const normalizedQuery = typeof query === 'string'
        ? query.trim().replace(/^([A-Za-z]{1,6})\/([A-Za-z])$/, '$1.$2')
        : query;
    const local = searchSpanishListings(normalizedQuery ?? '');
    // Master propio y proveedor EN PARALELO: antes el master (motor propio,
    // tope 2,5 s) bloqueaba en serie el arranque de Finnhub, así que con el
    // motor degradado cada búsqueda pagaba su latencia entera antes de
    // empezar la del proveedor. Son las mismas llamadas de siempre (sin
    // cuota extra), el master sigue mandando en la fusión (tickers
    // canónicos sin cuota) y el orden resultante no cambia. Excepción: un ISIN con
    // acierto en el master es LA empresa y no debe gastar proveedor, así
    // que con forma de ISIN el remoto espera a ver si el master acierta.
    const compactQuery = (normalizedQuery ?? '').replace(/[\s-]+/g, '').toUpperCase();
    const isIsinShape = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(compactQuery);
    const masterPromise = searchMasterCompanies(normalizedQuery ?? '');
    const remotePromise = isIsinShape
        ? null
        : withFetchDeadline(() => searchStocksOrThrow(normalizedQuery), 4500);
    // Si el remoto rechaza mientras el master aún tarda, el rechazo ya
    // tiene manejador; el await de abajo lo sigue viendo y cae al fallback.
    if (remotePromise) void remotePromise.catch(() => undefined);
    const master = await masterPromise;
    // Cobertura comprobada = listado local verificado O registro propio
    // (master): MSFT está en el master y aun así salía «cobertura de ficha
    // no comprobada» en cada búsqueda (auditoría 0d1ed8cf). Solo el
    // resultado que viene únicamente del proveedor queda «unknown».
    const coveredSymbols = new Set(
        [...local, ...master].map((row) => row.symbol.toUpperCase()),
    );
    const withCoverage = (stocks: StockWithWatchlistStatus[]): StockWithWatchlistStatus[] =>
        stocks.map((stock) => ({
            ...stock,
            fichaCoverage: classifyFichaCoverage(stock.symbol, coveredSymbols.has(stock.symbol.toUpperCase())),
        }));
    // ISIN exacto con acierto en el master: es LA empresa; el difuso del
    // proveedor solo anadiria homonimos tras ella.
    if (isIsinShape && master.length) {
        return { status: 'ok', stocks: withCoverage(master) };
    }
    try {
        const remote = await (remotePromise
            ?? withFetchDeadline(() => searchStocksOrThrow(normalizedQuery), 4500));
        const merged = mergeSpanishListings(normalizedQuery ?? '', local, [...master, ...remote]);
        if (merged.length === 0) {
            // Nada en local/master/proveedor: registro OFICIAL de la SEC
            // (gratis, sin cuota). Cubre erratas («Antrophic» -> ANT) y
            // emisores tan nuevos que Finnhub aún no indexa (IPO del día).
            const sec = await searchSecUniverse(normalizedQuery ?? '');
            if (sec.length) return { status: 'ok', stocks: withCoverage(rankSearchResults(normalizedQuery ?? '', sec)) };
        }
        return { status: 'ok', stocks: withCoverage(merged) };
    } catch (err) {
        console.error('Error in stock search:', err);
        // Fallback local + master: ambos caminos conservan la anotacion de
        // cobertura de ficha (withCoverage es idempotente).
        const fallback = mergeSpanishListings(normalizedQuery ?? '', withCoverage(local), withCoverage(master));
        if (fallback.length) return { status: 'ok', stocks: fallback };
        // Proveedor caído Y sin nada local: el registro SEC aún puede
        // ofrecer candidatas reales en vez de un error a secas.
        const sec = await searchSecUniverse(normalizedQuery ?? '');
        if (sec.length) return { status: 'ok', stocks: withCoverage(rankSearchResults(normalizedQuery ?? '', sec)) };
        return { status: 'error', stocks: [] };
    }
});

/**
 * Populares del buscador con ESTADO explicito: un fallo total de
 * proveedor/red devuelve `error` (el caller reintenta y avisa); la lista
 * vacia valida (sin clave Finnhub) es `ok` con []. Un [] a secas seria
 * indistinguible de "no hay nada que mostrar".
 */
export const getPopularStocks = cache(async (): Promise<PopularStocksResult> => {
    await requireAuthenticatedUser();
    const token = env.FINNHUB_API_KEY;
    if (!token) {
        // Finnhub es opcional: lista vacia valida, no un fallo.
        return { status: 'ok', stocks: [] };
    }
    const top = POPULAR_STOCK_SYMBOLS.slice(0, 10);
    const profiles = await Promise.all(
        top.map(async (sym) => {
            try {
                const url = `${FINNHUB_BASE_URL}/stock/profile2?symbol=${encodeURIComponent(sym)}&token=${token}`;
                const profile = await fetchJSON<FinnhubProfile2>(url, 3600);
                return { sym, profile } as { sym: string; profile: FinnhubProfile2 | null };
            } catch {
                return { sym, profile: null } as { sym: string; profile: FinnhubProfile2 | null };
            }
        })
    );
    const successful = profiles.filter(
        (r): r is { sym: string; profile: FinnhubProfile2 } => Boolean(r.profile?.name || r.profile?.ticker),
    );
    if (successful.length === 0) {
        // 0/10 con clave configurada: proveedor o red caidos. NO se cachea
        // como exito: el buscador reintentara y mostrara indicador.
        return { status: 'error' };
    }
    const stocks: StockWithWatchlistStatus[] = successful
        .map(({ sym, profile }) => {
            const symbol = sym.toUpperCase();
            return {
                symbol,
                name: profile.name || profile.ticker || symbol,
                exchange: normalizeExchangeLabel(profile.exchange) || 'US',
                type: 'Common Stock',
                isInWatchlist: false,
            };
        })
        .slice(0, 10);
    return { status: 'ok', stocks };
});

// TTL corto de los misses de cotización: acota el martilleo a Finnhub/Yahoo
// (cuota free) sin esconder un dato que aparezca después.
const QUOTE_MISS_TTL_MS = 30_000;
const quoteMisses = createNegativeCache(QUOTE_MISS_TTL_MS);

// Helper para obtener solo la cotización (más ligero que getStockFinancialData)
export async function getStockQuote(symbol: string): Promise<StockQuote | null> {
    await requireAuthenticatedUser();
    // Caché corta en memoria (45s): quote se llama en bucle (watchlist,
    // screener, oportunidades) y el dato es idéntico dentro de la ventana.
    // Un hit positivo vive 45 s; un miss (null) NO entra en cachedFetch (no
    // fija un fallo transitorio 45 s) pero se recuerda QUOTE_MISS_TTL_MS en
    // la caché negativa: sin ella cada carga reintentaba Finnhub + Yahoo (5 s)
    // por símbolo sin cotización. Pasado el TTL se vuelve a pedir.
    const key = `finnhub:quote:${symbol.trim().toUpperCase()}`;
    if (quoteMisses.has(key)) return null;
    // El miss se marca DENTRO del fetcher (donde se sabe si algún proveedor
    // falló de forma transitoria): con cachedFetch las llamadas concurrentes
    // comparten una sola ejecución y solo ella conoce la causa. Un 429, 5xx,
    // timeout o fallo de red NO se recuerda: solo la negativa válida.
    const quote = await cachedFetch(
        key,
        async () => {
            const outcome = { transient: false };
            const result = await fetchStockQuote(symbol, outcome);
            if (result === null && !outcome.transient) quoteMisses.mark(key);
            return result;
        },
        45,
    );
    // Los 45 s de caché pueden cruzar la apertura, el cierre o el límite intradía.
    if (quote?.t != null) {
        const kind = classifyQuoteKind(quote.t);
        if (kind === 'stale') return null;
        if (kind !== quote.kind) return { ...quote, kind };
    }
    return quote ?? null;
}

/** F358: cotizacion con frescura validada; la logica vive en el modulo
 * puro lib/market/quote-freshness (testeable con node --test). */
export type StockQuote = SanitizedQuote;

async function fetchStockQuote(symbol: string, outcome: { transient: boolean }): Promise<StockQuote | null> {
    // Try Finnhub first
    try {
        const token = env.FINNHUB_API_KEY;
        if (token) {
            const url = `${FINNHUB_BASE_URL}/quote?symbol=${encodeURIComponent(symbol)}&token=${token}`;
            const data = await fetchJSON<ProviderQuotePayload>(url, 60);
            // Verify we got valid data (Finnhub returns all zeros for invalid
            // symbols) y fresca (F358: la Data Cache sirve el ultimo valor
            // bueno indefinidamente bajo 429 sostenidos - stale-while-error).
            const quote = sanitizeFinnhubQuote(data);
            if (quote) {
                return quote;
            }
        }
    } catch (error) {
        if (isTransientUpstreamError(error)) outcome.transient = true;
        console.log('Finnhub quote failed for %s, trying Yahoo Finance...', symbol);
    }
    
    // Fallback al backend (Yahoo chart API) para mercados que Finnhub free
    // no cubre (IBEX .MC, .PA, .DE...). El backend cachea 60s por símbolo.
    const backendUrl = process.env.FMP_BACKEND_URL;
    if (backendUrl) {
        try {
            const path = `/api/market/quote/${encodeURIComponent(symbol)}`;
            const identityHeaders = await researchIdentityHeaders({
                method: 'GET',
                path,
            });
            const response = await fetch(`${backendUrl}${path}`, {
                headers: identityHeaders,
                // Timeout acotado: un backend caído no debe congelar la página.
                signal: AbortSignal.timeout(5000),
            });
            if (!response.ok && isTransientHttpStatus(response.status)) outcome.transient = true;
            if (response.ok) {
                const data = await response.json();
                // Provenance Yahoo (cierres diarios, SIN timestamp de la
                // vela exacta): NUNCA se pinta como cotizacion en vivo y NO se
                // le atribuye la fecha de otra serie (F358, exigencia del
                // auditor) - el consumidor rotula "precio de fecha desconocida".
                const yahooQuote = mapBackendYahooQuote(data);
                if (yahooQuote) {
                    return yahooQuote;
                }
            }
        } catch (error) {
            outcome.transient = true;
            console.error('Yahoo Finance quote also failed for %s:', symbol, error);
        }
    }
    
    return null;
}

