'use server';

import { requestLocale } from '@/lib/research/backend-error-locale';
import type { TrackedAnalysisStatus } from '@/lib/tracked-analysis-status';
import type { components } from '@/lib/research/openapi.generated';
import { revalidatePath } from 'next/cache';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest, jsonBody } from '@/lib/research/client';
import { requestCache } from '@/lib/cache/requestCache';
import { AppError, classifyError, getFriendlyErrorMessage, type ErrorCause } from '@/lib/types/errors';
import { getStockQuote, getStockValuationBasics } from '@/lib/actions/finnhub.actions';
import { getResearchCompanyBasics, type ResearchCompanyBasics } from '@/lib/actions/market-workspace.actions';
import { emptyWatchlistEntry } from '@/lib/watchlist/entry-fallback';
import { isBrokenCompanyName } from '@/lib/research/company-name';
import { isUsQuoteLine, quoteSymbolFor } from '@/lib/market/quote-symbol';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { hasPriorClose } from '@/lib/market/session-change';
import { sessionDateEt } from '@/lib/market/quote-freshness';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { EXTENDED_QUOTE_TIMEOUT_MS, EXTENDED_QUOTES_CONCURRENCY, EXTENDED_QUOTES_DEADLINE_MS, WATCHLIST_BACKEND_DEADLINE_MS, WATCHLIST_METRICS_CONCURRENCY, WATCHLIST_METRICS_TIMEOUT_MS, WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS, WATCHLIST_MONITOR_MIN_ATTEMPT_MS, WATCHLIST_QUOTE_BUDGET_MS, WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS, watchlistMonitorBudgetMs, withinBudget } from '@/lib/watchlist/read-budget';
import { chunkSymbols, ConcurrencyLimiter, LastGoodStore, mapWithConcurrency, MONITOR_CONCURRENCY, Singleflight } from '@/lib/watchlist/monitor-read';

// Helper para obtener userId (researchRequest añade la identidad firmada
// vía researchIdentityHeaders usando el usuario autenticado).
async function getUserId(): Promise<string> {
    return (await requireAuthenticatedUser()).id;
}

// Última lectura buena (10 min) para que un fallo transitorio al refrescar
// no borre la lista ni deje la valoración en 0/total: se sirve declarada
// como anterior (stale), nunca como vigente. La lista es por usuario; el
// monitor es dato de empresa (mismo para todos) y va por símbolo.
type WatchlistStateItems = { symbol: string; addedAt: Date; analysis?: TrackedAnalysisStatus | null }[];
const stateLastGood = new LastGoodStore<WatchlistStateItems>(50);
const monitorLastGood = new LastGoodStore<WatchlistMonitorItem>(500);

/** Resultado de una mutación de watchlist (serializable a cliente). */
export interface WatchlistMutationResult {
    success: boolean;
    /** Causa del fallo para decidir el toast (offline → Reintentar, duplicate...) */
    code?: ErrorCause;
    message?: string;
}

function failure(error: unknown, locale: 'es' | 'en' = 'es'): WatchlistMutationResult {
    return {
        success: false,
        code: classifyError(error),
        message: getFriendlyErrorMessage(error, { locale }),
    };
}

/** Entrada devuelta por GET /api/watchlist del backend research (tipo del OpenAPI generado). */
type WatchlistEntry = components['schemas']['WatchlistItemOut'];

// Obtener watchlist del usuario actual desde el backend research (/api/watchlist).
// `unavailable` distingue un fallo del backend de una watchlist realmente vacía (F386).
export async function getWatchlistState(): Promise<{
    items: WatchlistStateItems;
    unavailable: boolean;
    /** true = items es la última lectura buena, no una lectura vigente. */
    stale: boolean;
}> {
    let userId: string | null = null;
    try {
        userId = await getUserId();
        // Membership is transactional user state. Process-local TTL cannot be
        // invalidated across Vercel instances after add/remove elsewhere.
        // Por eso NO se cachea para servir en caliente: solo se rescata
        // ante un fallo, declarado stale, en vez de borrar la lista.
        const items = await researchRequest<WatchlistEntry[]>('/api/watchlist');
        if (!Array.isArray(items)) throw new Error('watchlist state malformed');
        const mapped = items.map((item) => ({
            symbol: item.symbol,
            analysis: item.analysis,
            addedAt: item.created_at ? new Date(item.created_at) : new Date()
        }));
        stateLastGood.set(userId, mapped);
        return { items: mapped, unavailable: false, stale: false };
    } catch (error) {
        console.error('getWatchlist error:', error);
        const last = userId ? stateLastGood.get(userId) : null;
        if (last) return { items: last, unavailable: true, stale: true };
        return { items: [], unavailable: true, stale: false };
    }
}

// Compatibilidad: los consumidores secundarios degradan a lista vacía sin romper.
export async function getWatchlist(): Promise<{ symbol: string; addedAt: Date }[]> {
    return (await getWatchlistState()).items;
}

type ThesisCoverage = components['schemas']['ThesisCoverageOut'];

function validThesisCoverage(coverage: ThesisCoverage | null): coverage is ThesisCoverage {
    if (!coverage) return false;
    const { followed, paused, evaluated, covered, generating, insufficient_data, pending, coverage_pct } = coverage;
    const counts = [followed, paused, evaluated, covered, generating, insufficient_data, pending];
    if (counts.some((n) => !Number.isSafeInteger(n) || n < 0)) return false;
    if (paused + evaluated !== followed || covered + generating + insufficient_data + pending !== evaluated) return false;
    if (!Number.isFinite(coverage_pct) || coverage_pct < 0 || coverage_pct > 100) return false;
    if (!evaluated) return coverage_pct === 0;
    // tracked_analysis.thesis_coverage redondea a una décima en Python.
    // Se admite el empate a media décima (1 / 16 → 6,2 %), sin imponer
    // el redondeo de Math.round ni convertir una ratio incoherente en cero.
    const tenths = coverage_pct * 10;
    return Number.isInteger(tenths) && Math.abs(tenths * evaluated - 1000 * covered) * 2 <= evaluated;
}

// Cobertura agregada de tesis de los valores seguidos: la métrica visible al
// entrar («tesis de SUS valores al entrar», aprobado 1-dic-2026).
export async function getWatchlistThesisCoverage(): Promise<{ coverage: ThesisCoverage | null; unavailable: boolean }> {
    try {
        await getUserId();
        // Tope propio sin reintento (read-budget): el global (15 s + 1 s +
        // 8 s) duplicaba la lectura sobre el backend cargado mientras el
        // slot ya había declarado «no disponible» a los 3 s de fila.
        const coverage = await researchRequest<ThesisCoverage>('/api/watchlist/thesis-coverage', {
            timeoutMs: WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS,
            retryOnTimeout: false,
        });
        if (!validThesisCoverage(coverage)) return { coverage: null, unavailable: true };
        return { coverage, unavailable: false };
    } catch (error) {
        console.error('getWatchlistThesisCoverage error:', error);
        return { coverage: null, unavailable: true };
    }
}

// Añadir a watchlist
export async function addToWatchlist(symbol: string, company?: string): Promise<WatchlistMutationResult> {
    try {
        const userId = await getUserId();
        // El nombre del master puede venir roto (A12-vivo: «CSL default.aspx.»):
        // no se persiste como `company` de la entrada; la fila se guarda solo
        // con el símbolo y el nombre se resuelve al leer (o se marca no
        // disponible). Un nombre roto guardado se publicaría en cada fila.
        const safeCompany = company && !isBrokenCompanyName(company) ? company : undefined;
        await researchRequest('/api/watchlist', {
            method: 'POST',
            body: jsonBody({
                symbol: symbol.toUpperCase(),
                ...(safeCompany ? { company: safeCompany } : {})
            })
        });
        requestCache.invalidate(`watchlist:${userId}`);
        stateLastGood.delete(userId);
        revalidatePath('/watchlist');
        revalidatePath(`/research/${encodeURIComponent(symbol.toUpperCase())}`);
        return { success: true };
    } catch (error) {
        console.error('addToWatchlist error:', error);
        return failure(error, await requestLocale());
    }
}

/**
 * Alta desde el buscador de la propia /watchlist: el símbolo puede venir con
 * sufijo de mercado (SAN.MC de Finnhub) y la watchlist guarda el ticker
 * canónico del master (SAN). El POST del backend NO resuelve alias (guarda
 * el literal), así que la canonicalización se hace aquí vía research; si el
 * master no conoce el símbolo se usa el literal, como hasta ahora.
 */
export async function addToWatchlistCanonical(
    symbol: string,
    company?: string,
): Promise<WatchlistMutationResult & { canonicalSymbol?: string }> {
    const normalized = symbol.trim().toUpperCase();
    const basics = await getResearchCompanyBasics(normalized);
    const canonical = basics?.ticker?.trim().toUpperCase() || normalized;
    const result = await addToWatchlist(canonical, company ?? basics?.name);
    // Solo estas dos respuestas confirman qué símbolo figura en la lista.
    return result.success || result.code === 'duplicate'
        ? { ...result, canonicalSymbol: canonical }
        : result;
}

// Eliminar de watchlist
export async function removeFromWatchlist(symbol: string): Promise<WatchlistMutationResult> {
    try {
        const userId = await getUserId();
        try {
            await researchRequest(`/api/watchlist/${encodeURIComponent(symbol)}`, {
                method: 'DELETE'
            });
        } catch (error) {
            // Idempotente: 404 = ya no estaba (quitado en otra pestaña o
            // dispositivo). El objetivo del usuario ya se cumple; mostrar
            // «error + Reintentar» dejaba la fila vieja y un reintento que
            // siempre vuelve a fallar.
            if (!(error instanceof AppError && error.statusCode === 404)) throw error;
        }
        requestCache.invalidate(`watchlist:${userId}`);
        stateLastGood.delete(userId);
        revalidatePath('/watchlist');
        revalidatePath(`/research/${encodeURIComponent(symbol.toUpperCase())}`);
        return { success: true };
    } catch (error) {
        console.error('removeFromWatchlist error:', error);
        return failure(error, await requestLocale());
    }
}
/**
 * Datos de mercado de una entrada de watchlist, resueltos por el LISTADO
 * REAL (master), nunca por el ticker desnudo.
 *
 * Antes la watchlist pedía Finnhub con el ticker pelado: para un emisor
 * no-US Finnhub free devuelve el gemelo americano — el ADR en USD del mismo
 * emisor (ASML salía a 1.743,94 US$ mientras su ficha research muestra la
 * línea de Amsterdam a 1.522,60 €, F253) u OTRO emisor (ALM -> Almonty) — y
 * la página lo formateaba siempre como USD. Además AENA salía «sin datos»
 * pese a tener cotización (Finnhub free no cubre BME; la ruta con sufijo
 * .MC sí, F254).
 *
 * Regla: el símbolo de cotización lo decide `quoteSymbolFor` con la bolsa y
 * divisa del master; sin correspondencia validada, «sin datos» honesto.
 * Perfil/métricas Finnhub SOLO para líneas US (quoteSymbol === ticker): en
 * un listado no-US serían del ADR o de un homónimo.
 */
export type WatchlistEntryData = {
    symbol: string;
    name: string;
    exchange: string | null;
    currency: string | null;
    price: number | null;
    change: number | null;
    changePercent: number | null;
    /** Cierre anterior de la MISMA cotización que da price/change (pc del
     *  proveedor, ya pasado a la unidad mayor como el precio; en la fila de
     *  cierre datado lo rellena applyDated desde /api/market/changes).
     *  Opcional para no romper los fixtures que construyen la fila a mano:
     *  ausente = no se pinta, nunca se deriva restando change del precio
     *  (con split/dividendo entre sesiones esa resta miente). */
    previousClose?: number | null;
    marketCap: number | null;
    /** True cuando el cap lo deriva el backend (precio x acciones): se marca «· derivado». */
    marketCapDerived: boolean;
    /** Divisa PROPIA del hecho de capitalización (A19): puede diferir de la
     *  del listado (hecho USD de emisora EUR); formatear con `currency`
     *  rotulaba dólares como euros. Null sin hecho: cae a `currency`. */
    marketCapCurrency: string | null;
    /** Fecha del hecho de capitalización (A19), visible bajo la cifra como
     *  en la ficha; sin ella un cap de hace meses parecía vigente. */
    marketCapAsOf: string | null;
    peRatio: number | null;
    /** 'ttm' = PER canónico backend cierre/BPA TTM; 'fy' = respaldo backend cierre/EPS diluido FY. Sin PER de proveedor (A17). */
    peKind: 'ttm' | 'fy' | null;
    /** Procedencia del PER (title de la celda): la cadena del backend («PER: cierre … / eps_diluted TTM…» o el motivo N/D). Null sin respuesta del backend. */
    peSource: string | null;
    /** Numerador del PER (A18): 'live' = precio vivo de la fila / BPA canónico
     *  (misma definición que la ficha); 'close' = último cierre fechado
     *  (pePriceDate) cuando no hay precio vivo. Visible junto al PER. */
    pePriceKind: 'live' | 'close' | null;
    pePriceDate: string | null;
    // F358: frescura del precio: 'live' = sesión en curso; 'close' = último
    // cierre fechado (con fecha en priceAsOf si se conoce). Un cierre NUNCA
    // se pinta como cotización actual.
    priceKind: 'live' | 'close' | null;
    priceAsOf: string | null;
    /** Procedencia del precio: proveedor e instante de la cotizacion (epoch s). */
    priceSource: string | null;
    priceTimestamp: number | null;
    /** true = cotiza fuera de EE. UU.: capitalización y PER no se piden a Finnhub (serían del ADR u homónimo). */
    metricsNotApplicable: boolean;
    /** Símbolo del listado real validado (p. ej. AENA.MC); null sin listado verificado. Lo usa la celda de objetivos de analistas. */
    quoteSymbol: string | null;
    /** true = la lectura de /api/watchlist/metrics falló (timeout, 5xx, red): una capitalización N/D NO significa que la fuente no la tenga. */
    metricsReadFailed?: boolean;
    /** true = la cotización no llegó dentro de su propio presupuesto (lib/watchlist/read-budget): sin precio vivo, pero cap/PER del backend sí. */
    quoteTimedOut?: boolean;
};

type BackendWatchlistMetrics = components['schemas']['WatchlistMetricsOut'];

type BackendMetricsRead = { data: BackendWatchlistMetrics | null; failed: boolean };

/** Respaldo propio del backend. Un fallo (timeout, 5xx, red) se distingue de
 *  una respuesta sin dato: antes ambos eran null y la leyenda decía «la fuente
 *  no facilita…» cuando solo no se había podido leer. */
// Tope de lecturas de cap/PER en vuelo (read-budget): la ráfaga por fila
// sin tope saturaba el threadpool que también sirve el monitor.
const metricsLimiter = new ConcurrencyLimiter(WATCHLIST_METRICS_CONCURRENCY);

function fetchBackendMetrics(symbol: string, budgetMs: number = WATCHLIST_BACKEND_DEADLINE_MS): Promise<BackendMetricsRead> {
    // Tope propio (r5-valor3): pasado el presupuesto de la FILA la lectura
    // cuenta como fallida («no se pudo leer a tiempo»), nunca como «la
    // fuente no lo da». La petición en sí declara su propio presupuesto
    // (WATCHLIST_METRICS_TIMEOUT_MS, un solo intento sin reintento tras
    // timeout): antes caía en el global de researchRequest (15 s + 1 s +
    // 8 s de reintento) y cada fila abandonada dejaba una segunda
    // ejecución completa compitiendo con el monitor. Con el tope
    // explícito la lectura abandonada por la fila termina una vez,
    // calienta la caché del backend y no se duplica.
    return withinBudget(
        metricsLimiter.run(() => researchRequest<BackendWatchlistMetrics>(
            `/api/watchlist/metrics/${encodeURIComponent(symbol)}`,
            { timeoutMs: WATCHLIST_METRICS_TIMEOUT_MS, retryOnTimeout: false },
        )),
        budgetMs,
    ).then(
        (read) => (read.timedOut ? { data: null, failed: true } : { data: read.value ?? null, failed: false }),
        () => ({ data: null, failed: true }),
    );
}

/** Cap y PER del backend cuando no hay línea de cotización validada: son
 *  cifras de su propia base (cap del proveedor o precio x acciones, PER
 *  cierre/BPA FY) y no dependen del símbolo de cotización. */
/** Base del PER del backend según su cadena de fuente: TTM canónico o FY. */
function backendPeKind(source: string | null): 'ttm' | 'fy' {
    return source?.includes(' TTM') ? 'ttm' : 'fy';
}

/**
 * PER con numerador vivo (A18): el backend declara el denominador canónico
 * (per_eps) y el cierre que usó; con precio vivo en la fila el PER se
 * recomputa precio vivo / per_eps, la misma definición que la ficha
 * (canonicalPer). Sin precio vivo queda el PER del cierre, fechado y
 * visible (antes la fecha solo vivía en el title y el PER de cierre se
 * leía junto a un precio vivo distinto).
 */
function livePer(
    metrics: BackendWatchlistMetrics | null,
    price: number | null,
    priceKind: 'live' | 'close' | null,
): { peRatio: number | null; pePriceKind: 'live' | 'close' | null; pePriceDate: string | null; peSource: string | null } {
    const per = metrics && typeof metrics.per === 'number' && Number.isFinite(metrics.per) && metrics.per > 0 ? metrics.per : null;
    const source = (metrics?.sources ?? []).find((src) => src.startsWith('PER:')) ?? null;
    if (per === null) return { peRatio: null, pePriceKind: null, pePriceDate: null, peSource: source };
    const eps = typeof metrics?.per_eps === 'number' && Number.isFinite(metrics.per_eps) && metrics.per_eps > 0
        ? metrics.per_eps : null;
    if (priceKind === 'live' && price !== null && price > 0 && eps !== null) {
        return {
            peRatio: price / eps,
            pePriceKind: 'live',
            pePriceDate: null,
            peSource: source?.replace(/cierre \d{4}-\d{2}-\d{2}/, 'precio vivo') ?? source,
        };
    }
    return {
        peRatio: per,
        pePriceKind: 'close',
        pePriceDate: typeof metrics?.per_price_date === 'string' ? metrics.per_price_date : null,
        peSource: source,
    };
}

function withBackendMetrics(base: WatchlistEntryData, read: BackendMetricsRead): WatchlistEntryData {
    const metrics = read.data;
    const cap = metrics && typeof metrics.market_cap === 'number' && Number.isFinite(metrics.market_cap) && metrics.market_cap > 0 ? metrics.market_cap : null;
    const sources = metrics?.sources ?? [];
    const per = livePer(metrics, base.price, base.priceKind);
    return {
        ...base,
        currency: base.currency ?? metrics?.currency ?? null,
        marketCap: cap,
        marketCapDerived: cap !== null && (metrics?.market_cap_derived ?? sources.some((src) => src.toLowerCase().includes('derivada'))),
        marketCapCurrency: metrics?.market_cap_currency ?? null,
        marketCapAsOf: metrics?.market_cap_as_of ?? null,
        peRatio: per.peRatio,
        peKind: per.peRatio !== null ? backendPeKind(per.peSource) : null,
        peSource: per.peSource,
        pePriceKind: per.pePriceKind,
        pePriceDate: per.pePriceDate,
        metricsNotApplicable: true,
        metricsReadFailed: read.failed,
    };
}

export async function getWatchlistEntryData(
    symbol: string,
    precomputedBasics?: ResearchCompanyBasics | null | Promise<ResearchCompanyBasics | null>,
): Promise<WatchlistEntryData> {
    const normalized = symbol.trim().toUpperCase();
    // Cap y PER del backend solo dependen del símbolo, no del master: la
    // lectura arranca YA, en paralelo con el master, en vez de encadenarse
    // tras él (antes la fila sumaba master + max(cotización, métricas); el
    // lote de basics de la página retenía las 12 lecturas de métricas).
    // Sin master el resultado se descarta: una lectura de más solo para
    // símbolos fuera de la base, nunca una cifra de otro emisor.
    const backendMetrics = fetchBackendMetrics(normalized);
    // La página de watchlist resuelve el master en su propia oleada para
    // conservar nombre/divisa aunque la cotización agote su presupuesto;
    // el resto de consumidores (inicio) la leen aquí como siempre.
    const basics = precomputedBasics !== undefined ? await precomputedBasics : await getResearchCompanyBasics(normalized);
    const quoteSymbol = quoteSymbolFor(basics, normalized);
    const base = emptyWatchlistEntry(normalized, basics, quoteSymbol);
    // Sin master no hay empresa en la base: nada que enseñar del backend.
    if (!basics) return base;
    // Sin línea de cotización validada no hay precio (nunca el gemelo US ni
    // un sufijo adivinado), pero la capitalización y el PER del backend son
    // de esta empresa: antes se devolvía la fila vacía sin pedirlos y AIR.PA
    // salía «la fuente no facilita…» con 154.990 M € en la base.
    if (!quoteSymbol) return withBackendMetrics(base, await backendMetrics);


    // Linea US derivada de bolsa/divisa, no de quoteSymbol === ticker (CGEO.L
    // cumple la igualdad y cotiza en GBX: sus metricas no son las de Finnhub).
    const usListing = isUsQuoteLine(basics, normalized);
    base.metricsNotApplicable = !usListing;
    // Cada lectura con su propio tope (lib/watchlist/read-budget): antes una
    // cotización lenta (respaldo Yahoo, hasta 5 s) agotaba el presupuesto de
    // la fila entera y se perdían también cap y PER del backend, que ya
    // habían llegado. Una cotización o unas métricas Finnhub cortadas cuentan
    // como ausentes (sin precio vivo; el cierre datado ocupa la celda).
    const [quoteRead, lightRead, backend] = await Promise.all([
        withinBudget(getStockQuote(quoteSymbol), WATCHLIST_QUOTE_BUDGET_MS),
        // De Finnhub solo se usa el nombre del perfil, y solo como respaldo
        // cuando el master no trae nombre: cap y PER son canónicos del
        // backend (A17/A18) y las métricas del proveedor ya no se leen.
        // Pedirlo siempre eran 2 llamadas por fila US (profile2 + metric)
        // contra la cuota free compartida, compitiendo con las cotizaciones
        // (429 -> respaldo Yahoo) y reteniendo la fila en el Promise.all
        // aunque el dato se tirara. Para no-US ni se pide (ADR u homónimo).
        usListing && !basics.name?.trim()
            ? withinBudget(getStockValuationBasics(normalized), WATCHLIST_QUOTE_BUDGET_MS)
            : Promise.resolve({ value: null, timedOut: false }),
        // Backend SIEMPRE en paralelo (A15-4): su PER canónico cierre/BPA
        // TTM es el de la ficha y manda sobre el peTTM de Finnhub; antes
        // solo se pedía para no-US o si Finnhub fallaba, y la watchlist
        // enseñaba otro PER que la ficha para la misma empresa. La lectura
        // ya va en vuelo desde antes del master (backendMetrics).
        backendMetrics,
    ]);
    const quote = quoteRead.value;
    const light = lightRead.value;

    // F358: la cotización llega con frescura validada en origen; solo se
    // muestra precio si hay kind ('live' o 'close' etiquetado), nunca stale.
    // Unidad de la cotización (Yahoo declara «GBp» en Londres: 118,25 p =
    // 1,1825 £). El precio se pasa a la unidad mayor antes de rotularlo con
    // la divisa del master (GBP); sin esto la fila decía «118,25 GBP» (×100).
    const quoteUnit = chartPriceUnit(quote?.currency ?? null);
    const masterUnit = chartPriceUnit(base.currency);
    const unitDivisor =
        quoteUnit && quoteUnit.divisor !== 1 && (!masterUnit || masterUnit.currency === quoteUnit.currency)
            ? quoteUnit.divisor
            : 1;
    const price =
        quote && typeof quote.c === 'number' && Number.isFinite(quote.c) && quote.c > 0
            ? quote.c / unitDivisor
            : null;
    const priceKind = price !== null ? quote?.kind ?? null : null;
    const priceAsOf = priceKind === 'close'
        ? quote?.closeDate ?? (quote?.t ? sessionDateEt(quote.t) : null)
        : null;
    // PER solo canónico del backend (A17): el respaldo Finnhub peTTM pintaba
    // un PER «· TTM» indistinguible del canónico justo cuando el backend
    // había decidido N/D con motivo (pérdidas TTM, split, BPA viejo) o no
    // tenía BPA — la watchlist enseñaba una cifra que la ficha niega. Sin
    // PER canónico, N/D con el motivo del backend. Capitalización también
    // solo canónica del backend (A18): preferir Finnhub en línea US hacía
    // que la watchlist enseñara otra cifra que la ficha (Yahoo) y que el
    // propio backend; ahora ficha y listas leen el mismo hecho con su
    // fuente y fecha, y sin él N/D con motivo, nunca otro proveedor.
    const backendRead = backend;
    const backendAll = backendRead?.data ?? null;
    const backendCap = backendAll && typeof backendAll.market_cap === 'number' && Number.isFinite(backendAll.market_cap) && backendAll.market_cap > 0 ? backendAll.market_cap : null;
    const backendDerived = (backendAll?.sources ?? []).some((src) => src.toLowerCase().includes('derivada'));
    const finalMarketCap = backendCap;
    const live = livePer(backendAll, price, priceKind);
    const finalPe = live.peRatio;

    return {
        ...base,
        name: basics?.name || light?.profile?.name || normalized,
        // La divisa visible la pone SOLO el master (curado): ni la del
        // proveedor (puede ser discordante, F163) ni un «USD» asumido por
        // ser línea US — sin divisa real, número pelado.
        // Master curado manda; para no-US el backend devuelve la divisa real
        // de la compañía y la rellena cuando el master no la conoce.
        // Precio pasado a la unidad mayor (peniques -> GBP): se rotula con la
        // unidad mayor, que coincide con la del master (o la declara la
        // cotización si el master no tiene divisa).
        currency: base.currency !== null && unitDivisor === 1
            ? base.currency
            : unitDivisor !== 1 && quoteUnit ? quoteUnit.currency : backendAll?.currency ?? null,
        price,
        change:
            price === null || !hasPriorClose(quote)
                ? null
                : typeof quote?.d === 'number' && Number.isFinite(quote.d)
                  ? quote.d / unitDivisor
                  : null,
        changePercent:
            price === null || !hasPriorClose(quote)
                ? null
                : typeof quote?.dp === 'number' && Number.isFinite(quote.dp)
                  ? quote.dp
                  : null,
        // El pc ya se leía para decidir si hay variación (hasPriorClose) y se
        // tiraba: la fila no podía enseñar «cierre anterior» como la ficha.
        previousClose:
            price === null || !hasPriorClose(quote) ? null : quote!.pc / unitDivisor,
        marketCap: finalMarketCap,
        marketCapDerived: backendCap !== null && (backendAll?.market_cap_derived ?? backendDerived),
        marketCapCurrency: backendAll?.market_cap_currency ?? null,
        marketCapAsOf: backendAll?.market_cap_as_of ?? null,
        peRatio: finalPe,
        peKind: finalPe !== null ? backendPeKind(live.peSource) : null,
        pePriceKind: live.pePriceKind,
        pePriceDate: live.pePriceDate,
        // Trazabilidad del número en el title: sin ella un PER erróneo (QA
        // 2026-10-19: AENA 2,0x por EPS FY mal cargado) parece dato oficial.
        // Sin etiqueta visible junto al número (decisión del dueño 2026-10-31:
        // nada de etiquetas de fuente en la UI).
        peSource: live.peSource,
        priceKind,
        priceAsOf,
        priceSource: price !== null ? quote?.source ?? null : null,
        priceTimestamp: price !== null ? quote?.t ?? null : null,
        metricsNotApplicable: !usListing,
        // Solo es «no se pudo leer» si falta alguna cifra que el backend
        // debía dar.
        metricsReadFailed: (backendRead?.failed ?? false) && (finalMarketCap === null || finalPe === null),
        quoteTimedOut: quoteRead.timedOut,
    };
}

// ---- Monitor denso (F: watchlist monitor) ----
// Datos propios/trazables del backend research: minimo 52 semanas desde
// market_prices, proximo resultado via NASDAQ publico (mismo conector que
// /api/calendar/earnings) y comparacion con el valor justo unico (tesis
// publicada o motor, con su etiqueta de procedencia).
// Cualquier pieza sin dato llega a null: la UI pinta N/D, nunca inventa.
export type WatchlistMonitorItem = components['schemas']['WatchlistMonitorItemOut'];

export type WatchlistMonitorResult = {
    items: Record<string, WatchlistMonitorItem>;
    earningsStatus: string;
    /** true = alguna lectura falló: los huecos NO son «sin valoración». */
    unavailable: boolean;
    /** true = parte de items es la última lectura buena, declarada anterior. */
    stale: boolean;
    /** Fecha (ISO) de la copia rescatada más antigua; null si todo es vigente. */
    staleAsOf?: string | null;
    /** Pedidos que el monitor no devolvió ni como último bueno. */
    missing: string[];
};

// Lecturas idénticas en vuelo comparten una sola petición por lote: la
// página, el refresco y las tarjetas no deben lanzar el mismo monitor
// varias veces contra el backend a la vez.
const monitorSingleflight = new Singleflight<WatchlistMonitorResult>();

type MonitorChunkResult = {
    chunk: string[];
    items: Record<string, WatchlistMonitorItem>;
    earningsStatus: string;
    failed: boolean;
    /**
     * true = el intento consumió (casi) todo su presupuesto: el backend
     * sigue calculando ese lote y lo dejará en su caché (clave por lote
     * ordenado, singleflight). El reintento útil es releer el MISMO lote
     * (misma clave: se une al cálculo en curso o acierta la caché), no
     * partirlo: las mitades son claves nuevas que recalculan desde cero
     * en paralelo con el cálculo original, justo la amplificación que
     * dejaba 50 de 56 sin respuesta con el backend cargado. Un fallo
     * RÁPIDO (5xx, símbolo que envenena el lote) sí se parte en mitades
     * para aislarlo: ahí no hay cálculo en curso que rescatar.
     */
    timedOut: boolean;
};

/**
 * Un intento de lote del monitor con tope propio y sin reintento tras
 * timeout del cliente HTTP (ver read-budget): el reintento útil es el de
 * `readWatchlistMonitor` (mismo lote o partido, según el fallo), no
 * repetir la misma lectura entera dentro del cliente.
 * `timeoutMs` viene ya recortado al deadline total de la lectura; sin
 * tiempo restante el lote resuelve fallido sin llamar al backend (un
 * intento condenado a abortar solo apila trabajo que no se cancela).
 */
async function fetchMonitorChunk(chunk: string[], timeoutMs: number): Promise<MonitorChunkResult> {
    if (timeoutMs <= 0) {
        return { chunk, items: {} as Record<string, WatchlistMonitorItem>, earningsStatus: 'unavailable', failed: true, timedOut: true };
    }
    const startedAt = Date.now();
    try {
        const data = await researchRequest<{
            items: Record<string, WatchlistMonitorItem>;
            earnings_status: string;
        }>(`/api/watchlist/monitor?tickers=${encodeURIComponent(chunk.join(','))}`, {
            timeoutMs,
            retryOnTimeout: false,
        });
        if (!data || typeof data.items !== 'object' || data.items === null || Array.isArray(data.items)) {
            throw new Error('watchlist monitor malformed');
        }
        return { chunk, items: data.items, earningsStatus: data.earnings_status ?? 'unavailable', failed: false, timedOut: false };
    } catch {
        // Consumir el presupuesto entero = timeout (el backend sigue con
        // el lote); fallar mucho antes = error rápido del lote. El 90 %
        // absorbe el redondeo del temporizador sin clasificar un 5xx
        // tardío pero respondido como cálculo en curso.
        const timedOut = Date.now() - startedAt >= timeoutMs * 0.9;
        return { chunk, items: {} as Record<string, WatchlistMonitorItem>, earningsStatus: 'unavailable', failed: true, timedOut };
    }
}

export async function getWatchlistMonitor(
    symbols: string[],
): Promise<WatchlistMonitorResult> {
    // Ordenados antes de trocear: la composición de cada lote de 12 (y su
    // clave de caché en el backend) no depende del orden de la lista, así
    // que reordenar o paginar no invalida los lotes ya calculados.
    const wanted = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))].sort();
    if (wanted.length === 0) return { items: {}, earningsStatus: 'skipped', unavailable: false, stale: false, staleAsOf: null, missing: [] };
    return monitorSingleflight.run(wanted.join(','), () => readWatchlistMonitor(wanted));
}

/** Compone el resultado desde los lotes terminados: parcial honesto. */
function buildMonitorResult(
    results: MonitorChunkResult[],
    wanted: string[],
    incomplete: boolean,
): WatchlistMonitorResult {
    const items: Record<string, WatchlistMonitorItem> = {};
    let unavailable = incomplete;
    // Símbolos servidos desde el último bueno; un éxito posterior del
    // mismo símbolo lo retira (ya es lectura vigente, no anterior).
    const rescued = new Map<string, number>();
    // Rescate declarado y FECHADO: último bueno por símbolo antes que un
    // 0/total que parece que la lista perdió su valoración. También cuando
    // el lote responde pero OMITE un símbolo: antes ese hueco contaba como
    // «sin valoración» en cabecera y N/D en fila mientras la tarjeta podía
    // enseñar otra cifra; ahora cabecera, fila y tarjeta leen la misma
    // copia, declarada anterior con su fecha.
    const rescue = (symbol: string) => {
        const last = monitorLastGood.getEntry(symbol);
        if (!last) return;
        items[symbol] = last.value;
        rescued.set(symbol, last.at);
    };
    for (const result of results) {
        if (result.failed) {
            unavailable = true;
            for (const symbol of result.chunk) {
                // Un éxito posterior del mismo símbolo (reintento) manda:
                // no rescatar encima de una lectura vigente ya compuesta.
                if (!(symbol in items)) rescue(symbol);
            }
            continue;
        }
        for (const [symbol, item] of Object.entries(result.items)) {
            const key = symbol.trim().toUpperCase();
            items[key] = item;
            rescued.delete(key);
            monitorLastGood.set(key, item);
        }
        for (const symbol of result.chunk) {
            if (!(symbol in items)) { unavailable = true; rescue(symbol); }
        }
    }
    const missing = wanted.filter((symbol) => !(symbol in items));
    if (missing.length > 0) unavailable = true;
    const earningsStatus = results.length === 0 || results.every((r) => r.failed)
        ? 'unavailable'
        : incomplete || results.some((r) => r.failed) ? 'partial' : results[0].earningsStatus;
    const staleAt = rescued.size > 0 ? Math.min(...rescued.values()) : null;
    return { items, earningsStatus, unavailable, stale: rescued.size > 0, staleAsOf: staleAt === null ? null : new Date(staleAt).toISOString(), missing };
}

async function readWatchlistMonitor(wanted: string[]): Promise<WatchlistMonitorResult> {
    const chunks = chunkSymbols(wanted);
    // Deadline total según el tamaño de la lista (read-budget): ningún
    // intento se pasa de él, así la lectura siempre resuelve —entera o
    // parcial declarada— dentro del presupuesto que espera el slot de la
    // página. Antes el slot cortaba a los 7,5 s fijos con la segunda
    // oleada de lotes aún sin empezar y la primera carga salía vacía.
    const budgetMs = watchlistMonitorBudgetMs(wanted.length);
    const deadline = Date.now() + budgetMs;
    const attemptTimeout = () => {
        const remaining = deadline - Date.now();
        return remaining < WATCHLIST_MONITOR_MIN_ATTEMPT_MS
            ? 0
            : Math.min(WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS, remaining);
    };
    // Lotes terminados, en orden de llegada: si el deadline vence con
    // fases aún en vuelo (cabeceras, parseo o cola del cliente HTTP por
    // encima del tope de cada intento), se devuelve el parcial ya
    // llegado en vez de que el slot descarte TODO —también los lotes
    // buenos— y pinte la lista entera sin respuesta.
    const completed: MonitorChunkResult[] = [];
    const tracked = async (chunk: string[]): Promise<MonitorChunkResult> => {
        const result = await fetchMonitorChunk(chunk, attemptTimeout());
        completed.push(result);
        return result;
    };
    const phases = (async (): Promise<WatchlistMonitorResult> => {
        // Fase A: primer intento de TODOS los lotes, concurrencia acotada
        // (todos a la vez saturaban el threadpool del backend y arrastraban
        // capitalización/PER, mismos hilos, a «sin respuesta a tiempo»).
        // Antes el reintento partido iba DENTRO del worker: un lote lento
        // retenía su hueco otros 3,5 s y los lotes en cola ni empezaban
        // antes del corte del slot. Ahora ningún reintento consume hueco
        // hasta que cada lote ha tenido su primer intento.
        const firstPass = await mapWithConcurrency(chunks, MONITOR_CONCURRENCY, tracked);
        // Fase B, según el tipo de fallo (ver MonitorChunkResult.timedOut):
        // - timeout: releer el MISMO lote a la misma concurrencia. El
        //   cálculo abortado sigue en el backend y deja el lote en caché
        //   (o el singleflight une la relectura al cálculo en curso);
        //   partirlo creaba claves nuevas y recalculaba en paralelo.
        // - fallo rápido: partir en dos mitades a doble concurrencia
        //   (cada mitad pesa la mitad) para aislar el símbolo que
        //   envenena el lote; degradación parcial por mitad.
        // Primero las relecturas (suelen ser acierto de caché) y después
        // las mitades, con el tiempo que quede de deadline.
        const sameKeyRetries = firstPass.filter((result) => result.failed && result.timedOut);
        const halves = firstPass
            .filter((result) => result.failed && !result.timedOut && result.chunk.length > 1)
            .flatMap((result) => {
                const mid = Math.ceil(result.chunk.length / 2);
                return [result.chunk.slice(0, mid), result.chunk.slice(mid)];
            });
        const retryPass = [
            ...(sameKeyRetries.length > 0
                ? await mapWithConcurrency(sameKeyRetries.map((r) => r.chunk), MONITOR_CONCURRENCY, tracked)
                : []),
            ...(halves.length > 0
                ? await mapWithConcurrency(halves, MONITOR_CONCURRENCY * 2, tracked)
                : []),
        ];
        // Un lote rescatado por su reintento deja de contar como fallido;
        // el que no se pudo reintentar (fallo rápido de un símbolo)
        // conserva su fallo.
        const retried = new Set(
            firstPass
                .filter((result) => result.failed && (result.timedOut || result.chunk.length > 1))
                .map((result) => result.chunk.join(',')),
        );
        const results = [
            ...firstPass.filter((result) => !retried.has(result.chunk.join(','))),
            ...retryPass,
        ];
        return buildMonitorResult(results, wanted, false);
    })();
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        return await Promise.race([
            phases,
            new Promise<WatchlistMonitorResult>((resolve) => {
                timer = setTimeout(
                    () => resolve(buildMonitorResult(completed, wanted, true)),
                    budgetMs,
                );
            }),
        ]);
    } finally {
        if (timer) clearTimeout(timer);
    }
}

// Pre/post-mercado (Yahoo via backend propio, cache 60s por ticker).
// Tope propio y sin reintento tras timeout (ver read-budget): es una
// línea complementaria y repetirla duplica trabajo en el backend justo
// cuando va lento.
async function fetchExtendedQuote(symbol: string, timeoutMs: number): Promise<ExtendedQuote | null> {
    try {
        return await researchRequest<ExtendedQuote>(
            `/api/companies/${encodeURIComponent(symbol.trim().toUpperCase())}/extended-quote`,
            { timeoutMs, retryOnTimeout: false },
        );
    } catch {
        return null;
    }
}

export async function getExtendedQuote(symbol: string): Promise<ExtendedQuote | null> {
    return fetchExtendedQuote(symbol, EXTENDED_QUOTE_TIMEOUT_MS);
}

/** Límite defensivo del batch de cotizaciones extendidas (una página entera cabe de sobras). */
const EXTENDED_QUOTES_BATCH_MAX = 100;

/**
 * Versión batch de getExtendedQuote: UNA invocación serverless por página en
 * vez de una por fila (medido en prod: 12 POSTs de acción por carga de
 * /watchlist solo para cotizaciones extendidas). Dentro de la invocación,
 * concurrencia acotada y plazo total (ver read-budget): antes los hasta
 * 100 símbolos salían en paralelo con reintento tras timeout y saturaban
 * el backend en cada carga de Cartera/Watchlist con el motor lento.
 * Pasado el plazo, el símbolo no empezado resuelve a null sin pedirlo;
 * el tope de cada petición además se recorta a lo que queda de plazo,
 * así el lote entero resuelve dentro de EXTENDED_QUOTES_DEADLINE_MS.
 */
export async function getExtendedQuotes(symbols: string[]): Promise<Record<string, ExtendedQuote | null>> {
    await requireAuthenticatedUser();
    const unique = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))].slice(0, EXTENDED_QUOTES_BATCH_MAX);
    const deadline = Date.now() + EXTENDED_QUOTES_DEADLINE_MS;
    const entries = await mapWithConcurrency(unique, EXTENDED_QUOTES_CONCURRENCY, async (symbol) => {
        const remainingMs = deadline - Date.now();
        if (remainingMs <= 0) return [symbol, null] as const;
        const quote = await fetchExtendedQuote(symbol, Math.min(EXTENDED_QUOTE_TIMEOUT_MS, remainingMs));
        return [symbol, quote] as const;
    });
    return Object.fromEntries(entries);
}
