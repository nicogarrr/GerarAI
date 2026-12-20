'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import {
    ECB_EURUSD_SYMBOL,
    LIVE_QUOTE_GROUPS,
    ecbReferenceQuote,
    hasLiveQuotes,
    parseYahooQuote,
    yahooChartRequest,
    type LiveMarketsResult,
    type LiveQuote,
    type LiveQuoteKind,
    type LiveQuoteSpec,
    type YahooChartMeta,
} from '@/lib/market/live-quotes';
import { freeSourcesEnabled } from '@/lib/free-sources/catalog';
import { fetchEcbEurUsdReference } from '@/lib/free-sources/ecb-eurusd';

const PER_SYMBOL_TIMEOUT_MS = 8_000;
const CONCURRENCY = 6;
/** Bajo el sondeo del panel (30 s) para que un poll no reciba lo mismo. */
const CACHE_TTL_SECONDS = 25;

async function fetchOne(spec: LiveQuoteSpec): Promise<LiveQuote | null> {
    try {
        const { url, init } = yahooChartRequest(spec.symbol);
        const resp = await fetch(url, { ...init, signal: AbortSignal.timeout(PER_SYMBOL_TIMEOUT_MS), cache: 'no-store' });
        if (!resp.ok) return null;
        const payload = await resp.json();
        const result = payload?.chart?.result?.[0];
        const meta = result?.meta as YahooChartMeta | undefined;
        // Barras diarias del MISMO response: el cierre de referencia sale de
        // ellas (por dia/sesion en la tz del mercado), no del meta.
        const bars = {
            timestamps: result?.timestamp as (number | null)[] | undefined,
            closes: result?.indicators?.quote?.[0]?.close as (number | null)[] | undefined,
        };
        return parseYahooQuote(spec, meta ?? null, bars, Date.now());
    } catch {
        return null;
    }
}

/**
 * EUR/USD no se pide a Yahoo: es la referencia diaria del BCE, la
 * misma cifra/fecha/fuente que el indicador de Mercados y la serie
 * que usa la conversión de Cartera. Si la fuente BCE está apagada
 * (FREE_SOURCES_ENABLED=0) o no responde, la fila queda N/D: nunca
 * se sustituye por el intradía de Yahoo, que era la segunda cifra
 * contradictoria en la misma pantalla.
 */
async function fetchEcbEurUsd(spec: LiveQuoteSpec): Promise<LiveQuote | null> {
    if (!freeSourcesEnabled(process.env)) return null;
    return ecbReferenceQuote(spec, await fetchEcbEurUsdReference());
}

async function fetchGroup(group: { key: LiveQuoteKind; specs: LiveQuoteSpec[] }): Promise<LiveMarketsResult> {
    const specs = group.specs;
    const results = new Map<string, LiveQuote | null>();
    // Reuse each slot as soon as its symbol settles. Fixed waves leave up
    // to five slots idle behind one slow response in every wave.
    let next = 0;
    const worker = async () => {
        while (next < specs.length) {
            const spec = specs[next++];
            results.set(spec.symbol, await (spec.symbol === ECB_EURUSD_SYMBOL ? fetchEcbEurUsd(spec) : fetchOne(spec)));
        }
    };
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, specs.length) }, worker));
    const snapshot: LiveMarketsResult = {
        fetchedAt: Date.now(),
        groups: [{ key: group.key, quotes: specs.map((spec) => results.get(spec.symbol) ?? null) }],
    };
    // Reject inside the cache fetcher: outages must not be cached as a fresh
    // successful snapshot. Partial failures still return per-row nulls.
    if (!hasLiveQuotes(snapshot)) throw new Error('live_quotes_unavailable');
    return snapshot;
}

/**
 * Cotizaciones de UN grupo (pestaña) del panel /mercados, directas de
 * Yahoo (sin pasar por el backend de la VM), bajo demanda: abrir la página
 * solo pide el grupo visible y cambiar de pestaña pide ese grupo, nunca
 * los 212 símbolos de los cinco grupos. Un simbolo caido no tumba los
 * demas: llega null y la UI pinta N/D solo en su fila.
 */
export async function getLiveMarketGroup(kind: LiveQuoteKind, waitForRefresh = false): Promise<LiveMarketsResult> {
    await requireAuthenticatedUser();
    // El argumento llega del cliente: solo grupos del catálogo, nada más.
    const group = LIVE_QUOTE_GROUPS.find((g) => g.key === kind);
    if (!group) throw new Error('live_quotes_unknown_group');
    // Caché selectiva por grupo + stale-while-revalidate: cada pestaña
    // visitada tiene su entrada; el poll del panel (30 s) ya no paga la
    // ronda a Yahoo tras caducar, se sirve la última foto buena al instante
    // (su fetchedAt declara la antigüedad en la UI) mientras se recalcula
    // en segundo plano. Si Yahoo cae, la foto anterior se conserva hasta
    // 10 min en vez de dejar el panel vacío. Los grupos no visitados no
    // crean entrada ni gastan una sola petición.
    return cachedFetch(`live-markets:v4:${group.key}`, () => fetchGroup(group), CACHE_TTL_SECONDS, {
        staleSeconds: 600,
        // El panel visible tiene su copia. Tras caducar el TTL espera la
        // actualización compartida en vez de ir un sondeo por detrás.
        waitForRefresh: waitForRefresh === true,
        refreshAheadRatio: 0.8,
    });
}
