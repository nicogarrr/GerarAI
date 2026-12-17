'use server';

import { getWatchlistEntryData, getWatchlistState } from '@/lib/actions/watchlist.actions';
import { getResearchCompaniesBasics, getResearchCompanyBasics } from '@/lib/actions/market-workspace.actions';
import { probeQuoteFromBackend, type ProbeQuote } from '@/lib/market/probe-quote';
import { selectDatedClose, type ProviderQuotePayload } from '@/lib/market/quote-freshness';
import { researchRequest } from '@/lib/research/client';
import { fetchDatedChanges, type DatedChange } from '@/lib/market/dated-change';
import { getFairValueReading, getScreenerStocksReal, type FairValueSource } from '@/lib/actions/screener.actions';
import { DCF_MIN_UPSIDE_PCT, selectDcfCandidates } from '@/lib/overview/dcf-candidates';
import { fairValueGapPercent } from '@/lib/portfolio/holding-signals';
import type { ServerTimer } from '@/lib/home/server-timing';
import { WATCHLIST_ROW_BUDGET_MS, withinBudget } from '@/lib/watchlist/read-budget';
import { displayCompanyName, isBrokenCompanyName } from '@/lib/research/company-name';

/**
 * Lecturas agregadas del inicio.
 *
 * Next serializa las server actions que lanza un mismo cliente: cada una
 * espera a que acabe la anterior. El inicio hacia ~20 llamadas sueltas (una
 * por simbolo para precio y DCF) y la ultima tardaba ~9 s en empezar. Aqui
 * el fan-out por simbolo ocurre en el servidor, con concurrencia acotada
 * para no saturar el limitador del backend, y el cliente hace una sola
 * llamada por seccion.
 */

const SERVER_CONCURRENCY = 3;

async function mapPool<T, R>(items: T[], size: number, fn: (item: T) => Promise<R>): Promise<R[]> {
    const out = new Array<R>(items.length);
    let next = 0;
    const worker = async () => {
        while (next < items.length) {
            const index = next++;
            out[index] = await fn(items[index]);
        }
    };
    await Promise.all(Array.from({ length: Math.min(size, items.length) }, worker));
    return out;
}

export type HomeWatchlistItem = {
    symbol: string;
    name: string;
    /** El nombre del master es un fragmento de URL/fichero (A12-vivo:
     * «CSL default.aspx.»): la fila muestra el símbolo y «Nombre no
     * disponible» en vez del nombre roto. */
    nameUnavailable: boolean;
    // null = sin cotizacion disponible: nunca se fabrica un 0.
    price: number | null;
    currency: string | null;
    changePercent: number | null;
    // F358: frescura del precio; un cierre se etiqueta con su fecha si la fuente la da.
    priceKind: 'live' | 'close' | null;
    priceAsOf: string | null;
    /** Procedencia del precio: misma fuente y hora que watchlist/screener. */
    priceSource: string | null;
    priceTimestamp: number | null;
    priceRegisteredAt: string | null;
    /** Motivo de N/D: corte de fila, corte de proveedor, error o respuesta sin precio. */
    noQuoteReason: 'timedOut' | 'quoteTimedOut' | 'error' | 'missing' | null;
};

export type HomeWatchlistPreview = {
    unavailable: boolean;
    total: number;
    items: HomeWatchlistItem[];
};

/**
 * `timer` (solo observabilidad, lo pasa el route handler): anota en el
 * Server-Timing cada sub-lectura por separado (`state`, `basics`, `dated`,
 * `quote-N` = cotización del símbolo N, que topa en WATCHLIST_ROW_BUDGET_MS si
 * agotó el presupuesto). Sin `timer` no cambia nada. Las lecturas corren en
 * paralelo: los tramos se solapan y NO suman el total.
 */
export async function getHomeWatchlistPreview(limit: number, timer?: ServerTimer): Promise<HomeWatchlistPreview> {
    // Un cliente no puede enviar funciones: este guard solo cubre una llamada directa mal formada.
    const timed = <T,>(name: string, fn: () => Promise<T>): Promise<T> =>
        timer && typeof timer.measure === 'function' ? timer.measure(name, fn) : fn();
    const { items, unavailable } = await timed('state', () => getWatchlistState());
    if (unavailable) return { unavailable: true, total: 0, items: [] };
    const pageItems = items.slice(0, limit);
    const pageSymbols = pageItems.map((item) => item.symbol);
    // Mismo patrón que la página /watchlist (medido en prod): cierres
    // datados, masters y cotizaciones se lanzan A LA VEZ; antes los cierres
    // se esperaban en serie y el master era un GET /api/companies/{ticker}
    // por símbolo (N peticiones) seguido de la cadena quote/metrics por
    // símbolo, y la sección entera del inicio esperaba esa suma (344 ms
    // medidos frente a 64 ms de cartera, 11-nov-2026).
    const datedChangesPromise = timed('dated', () => fetchDatedChanges(pageSymbols));
    // El master (nombre, bolsa, divisa) en UNA petición agregada al backend,
    // fuera del presupuesto: conserva nombre/divisa aunque la cotización
    // agote el suyo. Si el backend aún no sirve el agregado (despliegue
    // escalonado front/back) se mantiene la oleada por símbolo.
    const batchedBasics = await timed('basics', () => getResearchCompaniesBasics(pageSymbols));
    const basicsPromises = pageItems.map((item) => {
        const symbol = item.symbol.trim().toUpperCase();
        return batchedBasics
            ? Promise.resolve(batchedBasics[symbol] ?? null)
            : getResearchCompanyBasics(symbol);
    });
    // Presupuesto por símbolo (mismo tope de 3 s que /watchlist): en una
    // instancia fría la cadena de cotización estiraba la sección a 7-9 s.
    // Pasado el tope la tarjeta usa el CIERRE DATADO etiquetado (misma
    // fuente que watchlist, Movers y Mercado, F358), nunca un «sin datos»
    // fabricado ni una espera ilimitada. Las lecturas siguen en vuelo y
    // calientan las cachés para la siguiente carga.
    const entryPromises = pageItems.map(async (item, index) => {
        try {
            const result = await withinBudget(
                basicsPromises[index].then((basics) => timed(`quote-${index}`, () => getWatchlistEntryData(item.symbol, basics))),
                WATCHLIST_ROW_BUDGET_MS,
            );
            return result.timedOut ? { kind: 'timedOut' as const } : { kind: 'read' as const, entry: result.value };
        } catch {
            return { kind: 'error' as const };
        }
    });
    const [datedChanges, basicsList, entries] = await Promise.all([
        datedChangesPromise.catch((): Record<string, DatedChange> => ({})),
        Promise.all(basicsPromises.map((promise) => promise.catch(() => null))),
        Promise.all(entryPromises),
    ]);
    const preview = pageItems.map((item, index): HomeWatchlistItem => {
        const symbol = item.symbol.trim().toUpperCase();
        const basics = basicsList[index] ?? null;
        const result = entries[index];
        const entry = result.kind === 'read' ? result.entry : null;
        // Mismo criterio que Seguimiento: nunca retroceder de sesión al
        // recibir el lote de cierres, aunque se haya registrado más tarde.
        const candidate = entry && entry.priceKind === 'live' ? undefined : datedChanges[symbol];
        const dated = selectDatedClose(candidate, entry);
        if (dated) {
            const rawName = entry?.name ?? basics?.name ?? symbol;
            return {
                symbol,
                name: displayCompanyName(rawName, symbol),
                nameUnavailable: isBrokenCompanyName(rawName),
                price: dated.price,
                currency: dated.currency,
                changePercent: dated.changePercent,
                priceKind: 'close',
                priceAsOf: dated.date,
                priceSource: dated.source,
                priceTimestamp: null,
                priceRegisteredAt: dated.registeredAt,
                noQuoteReason: null,
            };
        }
        if (entry) {
            return {
                symbol: entry.symbol,
                name: displayCompanyName(entry.name, entry.symbol),
                nameUnavailable: isBrokenCompanyName(entry.name),
                price: entry.price,
                currency: entry.currency,
                changePercent: entry.changePercent,
                priceKind: entry.priceKind,
                priceAsOf: entry.priceAsOf,
                priceSource: entry.priceSource,
                priceTimestamp: entry.priceTimestamp,
                priceRegisteredAt: null,
                noQuoteReason: entry.price === null ? (entry.quoteTimedOut ? 'quoteTimedOut' : 'missing') : null,
            };
        }
        // Presupuesto agotado o proveedor caído sin cierre datado: N/D
        // honesto, pero CON nombre y divisa del master si se resolvió (un
        // cierre en € no sale en $); nunca se fabrica un 0.
        const fallbackName = basics?.name ?? symbol;
        return { symbol, name: displayCompanyName(fallbackName, symbol), nameUnavailable: isBrokenCompanyName(fallbackName), price: null, currency: basics?.currency ?? null, changePercent: null, priceKind: null, priceAsOf: null, priceSource: null, priceTimestamp: null, priceRegisteredAt: null, noQuoteReason: result.kind === 'read' ? 'missing' : result.kind };
    });
    return { unavailable: false, total: items.length, items: preview };
}

export type HomeOpportunity = {
    symbol: string;
    name: string;
    price: number;
    currency: string | null;
    fairValue: number;
    fairValueCurrency?: string | null;
    upside: number;
    /** true = el DCF no es publicable: orientacion del motor, no valoracion final. */
    orientation?: boolean;
    publishable?: boolean;
    stale?: boolean;
    /** Procedencia del valor justo único («Tesis publicada v3», «Motor de valoración»…). */
    fairValueLabel?: string;
    fairValueAsOf?: string | null;
    fairValueSource?: FairValueSource;
    fairValueMethod?: string | null;
    fairValueWarnings?: string[];
    /** Sesión del precio pintado: 'close' = cierre fechado (priceAsOf),
     *  'live' = sesión en curso (priceAsOf = día de sesión si consta).
     *  Sin esto, tarjetas de mercados distintos mezclaban sesiones sin decirlo. */
    priceKind?: 'live' | 'close' | null;
    priceAsOf?: string | null;
};

export type HomeOpportunityProbe = {
    evaluated: boolean;
    opportunity: HomeOpportunity | null;
};

/** Lote del backend: UNA llamada para las N candidatas del sondeo (Yahoo con
 * cache Redis compartida de 60s) en vez de N fetches Finnhub/Yahoo desde
 * Vercel con cache en memoria por instancia. Medido 2026-10-31: el POST del
 * bundle de Inicio tardaba 6.959 ms y la cuota Finnhub free (60 req/min
 * compartida por toda la app) se agotaba con pocas cargas. Simbolo sin dato
 * en el lote -> fallback por candidata (getWatchlistEntryData). */
async function fetchProbeQuotes(symbols: string[]): Promise<Map<string, ProbeQuote>> {
    const out = new Map<string, ProbeQuote>();
    if (symbols.length === 0) return out;
    try {
        const data = await researchRequest<{ quotes?: Record<string, ProviderQuotePayload | null> }>(
            '/api/market/quotes/batch',
            { method: 'POST', body: JSON.stringify({ symbols }) },
        );
        for (const [sym, payload] of Object.entries(data?.quotes ?? {})) {
            const probe = probeQuoteFromBackend(payload);
            if (probe) out.set(sym, probe);
        }
    } catch {
        // El lote caido no rompe el sondeo: cada candidata usa su camino propio.
    }
    return out;
}

export async function getHomeOpportunities(params: {
    marketCapMoreThan: number;
    limit: number;
    candidateLimit: number;
}): Promise<HomeOpportunityProbe[]> {
    const screener = await getScreenerStocksReal({
        marketCapMoreThan: params.marketCapMoreThan,
        limit: params.limit,
    });
    // Se prueban primero las candidatas con fundamentales persistidos (sin ellos
    // el DCF no es calculable); orden estable y sin símbolos duplicados.
    const candidates = selectDcfCandidates(screener, params.candidateLimit);
    const probeQuotes = await fetchProbeQuotes(candidates);
    return mapPool(candidates, SERVER_CONCURRENCY, async (sym): Promise<HomeOpportunityProbe> => {
        try {
            // Precio y divisa del LISTADO REAL (master): getStockQuote con el
            // ticker desnudo resolvia en la linea US y no traia divisa.
            const batched = probeQuotes.get(sym.trim().toUpperCase()) ?? null;
            const [reading, listing] = await Promise.all([
                getFairValueReading(sym),
                batched ? Promise.resolve(batched) : getWatchlistEntryData(sym),
            ]);
            const currentPrice = listing.price ?? 0;
            if (reading && currentPrice > 0) {
                // Una referencia histórica u orientativa sí se evaluó,
                // pero no es una oportunidad que se pueda ordenar hoy.
                if (!reading.publishable || reading.stale) {
                    return { evaluated: true, opportunity: null };
                }
                const upside = fairValueGapPercent(currentPrice, listing.currency, reading);
                if (upside === null) {
                    return { evaluated: false, opportunity: null };
                }
                return {
                    evaluated: true,
                    opportunity: upside > DCF_MIN_UPSIDE_PCT
                        ? {
                            symbol: sym,
                            name: sym,
                            price: currentPrice,
                            currency: listing.currency,
                            fairValue: reading.value,
                            fairValueCurrency: reading.currency,
                            upside,
                            // Solo llega aqui lo publicable (lo orientativo se
                            // retiene arriba); orientation queda en false por
                            // compatibilidad con respuestas ya cacheadas.
                            orientation: false,
                            publishable: reading.publishable,
                            stale: reading.stale,
                            fairValueLabel: reading.label,
                            fairValueAsOf: reading.asOf,
                            fairValueSource: reading.source,
                            priceKind: 'priceKind' in listing ? listing.priceKind : 'close',
                            priceAsOf: listing.priceAsOf ?? null,
                            fairValueMethod: reading.method,
                            ...(reading.warnings?.length ? { fairValueWarnings: reading.warnings } : {}),
                        }
                        : null,
                };
            }
            return { evaluated: false, opportunity: null };
        } catch {
            return { evaluated: false, opportunity: null };
        }
    });
}
