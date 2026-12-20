'use server';

import { researchRequest } from '@/lib/research/client';
import { getResearchCompaniesBasics, getResearchCompanyBasics } from '@/lib/actions/market-workspace.actions';
import { quoteSymbolFor } from '@/lib/market/quote-symbol';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS,
    ANALYST_TARGETS_CONCURRENCY,
    ANALYST_TARGETS_REQUEST_TIMEOUT_MS,
} from '@/lib/market/analyst-targets-budget';
import { ConcurrencyLimiter } from '@/lib/watchlist/monitor-read';

/**
 * Consenso de precios objetivo por analista para listas (watchlist/cartera).
 *
 * Fuente gratuita y NO oficial (Yahoo Finance, agregado de analistas): la
 * celda declara fuente y hora de obtención, la divisa es la declarada por
 * Yahoo para el listado consultado (o número pelado si no la declara) y un
 * fallo o una ausencia devuelven estado, nunca cifras inventadas.
 */
export type ListingAnalystTargets = {
    status: 'available' | 'empty' | 'unavailable';
    /** Media del consenso; null sin consenso. */
    mean: number | null;
    /** Divisa declarada por Yahoo para el listado; null si no la declara. */
    currency: string | null;
    /** Firmas con objetivo en los últimos 12 meses. */
    firms: number;
    fetchedAt: number | null;
    source: string;
    note: string | null;
    /** Código estable de la nota (el front la traduce; `note` va en castellano). */
    noteCode?: 'fetch_failed' | 'not_equity' | 'consensus_only' | 'no_targets' | 'with_press' | 'no_listing' | null;
    /** Tipo de instrumento declarado por Yahoo cuando no es una acción. */
    instrumentType?: string | null;
};

interface BackendAnalystTargets {
    status?: 'available' | 'empty' | 'unavailable';
    source?: string;
    fetched_at?: number;
    currency?: string | null;
    consensus?: { mean?: number | null } | null;
    rows?: unknown[];
    note?: string | null;
    note_code?: ListingAnalystTargets['noteCode'];
    instrument_type?: string | null;
}

/**
 * `quoteSymbol` opcional: la página que ya resolvió el listado real
 * (watchlist) lo pasa y evita otra llamada de basics. `null` explícito =
 * sin listado verificado: no se consulta nada (un ticker desnudo puede
 * resolver a otro emisor). Omitido = se resuelve aquí (cartera).
 */
export async function getListingAnalystTargets(
    ticker: string,
    quoteSymbol?: string | null,
): Promise<ListingAnalystTargets | null> {
    const normalized = ticker.trim().toUpperCase();
    if (!normalized) return null;
    const startedAt = Date.now();
    let listing: string | null;
    if (quoteSymbol === undefined) {
        const basics = await getResearchCompanyBasics(normalized);
        listing = quoteSymbolFor(basics, normalized);
    } else {
        listing = quoteSymbol;
    }
    // Sin listado verificado no se consulta nada (un ticker desnudo puede
    // ser otro emisor) y reintentar no lo arregla: estado terminal con
    // motivo (`no_listing`), no el null transitorio que la celda pintaba
    // como «no se pudo consultar» con botón de reintento inútil.
    if (!listing) return noListingTargets();
    // Presupuesto TOTAL de la fila: resolver el listado (basics, hasta 4 s)
    // más la petición (6 s) sumaba ~10 s, por encima del aborto del lote
    // en cliente (8 s): la fila caía a timeout aunque el consenso llegara
    // después, y el reintento repetía el ciclo. Lo ya gastado en basics
    // se descuenta; sin margen útil se resuelve parcial «no disponible»
    // con reintento, sin lanzar otra lectura condenada.
    const remainingMs = ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS - (Date.now() - startedAt);
    return fetchTargetsForListing(listing, remainingMs);
}

/** Consenso de UN listado ya resuelto con el margen que queda del
 *  presupuesto de la fila/lote (nunca un presupuesto nuevo por fase:
 *  basics + consenso comparten el mismo reloj). */
async function fetchTargetsForListing(
    listing: string,
    remainingMs: number,
): Promise<ListingAnalystTargets | null> {
    if (remainingMs < 500) return unavailableTargets();
    try {
        const timeoutMs = Math.min(ANALYST_TARGETS_REQUEST_TIMEOUT_MS, remainingMs);
        const data = await researchRequest<BackendAnalystTargets>(
            // El presupuesto de la fila viaja al motor: sin él, la ruta
            // esperaba hasta 13 s (presupuesto de la ficha con prensa)
            // por una fila que esta capa abandona a los 6 s, reteniendo
            // la conexión y el hueco de concurrencia de Yahoo. El motor
            // corta 500 ms antes para que su respuesta degradada llegue
            // antes que este timeout, no después.
            `/api/companies/${encodeURIComponent(listing)}/analyst-targets?budget_ms=${Math.max(500, timeoutMs - 500)}`,
            // Sin reintento tras timeout: con él, esta lectura tardaba hasta
            // 7 s + 1 s + 7 s en servidor mientras el cliente aborta el lote
            // entero a los 8 s (ANALYST_TARGETS_BATCH_TIMEOUT_MS), así que
            // TODAS las filas caían a N/D con reintento aunque el consenso
            // llegara a los 9 s, y el reintento manual repetía el ciclo.
            // 6 s deja margen para que el lote responda dentro del aborto.
            { timeoutMs, retryOnTimeout: false },
        );
        const mean = typeof data.consensus?.mean === 'number' && Number.isFinite(data.consensus.mean) && data.consensus.mean > 0
            ? data.consensus.mean
            : null;
        return {
            status: data.status ?? 'unavailable',
            mean,
            currency: typeof data.currency === 'string' && data.currency.trim() !== '' ? data.currency.trim().toUpperCase() : null,
            firms: Array.isArray(data.rows) ? data.rows.length : 0,
            fetchedAt: typeof data.fetched_at === 'number' ? data.fetched_at : null,
            source: data.source ?? 'Yahoo Finance (no oficial), agregado de analistas',
            note: data.note ?? null,
            noteCode: data.note_code ?? null,
            instrumentType: data.instrument_type ?? null,
        };
    } catch {
        return null;
    }
}

/** Sin listado verificado: terminal honesto sin reintento (el consenso no
 *  se consulta para no mezclar emisores; no es un fallo del proveedor). */
function noListingTargets(): ListingAnalystTargets {
    return {
        status: 'empty',
        mean: null,
        currency: null,
        firms: 0,
        fetchedAt: null,
        source: 'Yahoo Finance (no oficial), agregado de analistas',
        note: null,
        noteCode: 'no_listing',
        instrumentType: null,
    };
}

/** Parcial honesto de una fila sin consenso a tiempo (error + reintento
 *  en la celda, nunca «sin objetivos», que afirmaría otra cosa). */
function unavailableTargets(): ListingAnalystTargets {
    return {
        status: 'unavailable',
        mean: null,
        currency: null,
        firms: 0,
        fetchedAt: null,
        source: 'Yahoo Finance (no oficial), agregado de analistas',
        note: null,
        noteCode: 'fetch_failed',
        instrumentType: null,
    };
}

// Tope de consensos en vuelo entre todos los lotes de la instancia
// (analyst-targets-budget): la ráfaga sin tope competía con el monitor
// y las métricas de la misma pantalla por el threadpool del motor.
const analystTargetsLimiter = new ConcurrencyLimiter(ANALYST_TARGETS_CONCURRENCY);

/**
 * Consenso de un listado pasando por el limitador: el margen restante se
 * calcula AL LLEGAR EL TURNO, no al encolar, así una fila que esperó en
 * cola más que su presupuesto resuelve «no disponible» sin lanzar una
 * lectura condenada (fetchTargetsForListing ya corta bajo 500 ms).
 */
function fetchTargetsBounded(
    listing: string,
    remainingMs: () => number,
): Promise<ListingAnalystTargets | null> {
    return analystTargetsLimiter.run(() => fetchTargetsForListing(listing, remainingMs()));
}

/** Límite defensivo del batch (una página de watchlist cabe de sobras). */
const ANALYST_TARGETS_BATCH_MAX = 100;

export type AnalystTargetsBatchItem = { symbol: string; quoteSymbol?: string | null };

/**
 * Versión batch de getListingAnalystTargets: UNA invocación serverless por
 * página en vez de una por fila (medido en prod: 12 POSTs de acción por
 * carga de /watchlist solo para objetivos de analistas). Las peticiones al
 * backend salen en paralelo dentro de la misma invocación.
 */
export async function getListingAnalystTargetsBatch(
    items: AnalystTargetsBatchItem[],
): Promise<Record<string, ListingAnalystTargets | null>> {
    await requireAuthenticatedUser();
    const startedAt = Date.now();
    const remainingMs = () => ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS - (Date.now() - startedAt);
    const seen = new Map<string, AnalystTargetsBatchItem>();
    for (const item of items.slice(0, ANALYST_TARGETS_BATCH_MAX)) {
        const symbol = item.symbol?.trim().toUpperCase();
        if (!symbol) continue;
        // '-' conserva el null explícito (sin listado verificado) en la
        // clave que devuelve el lote; '' es resolver en servidor.
        const key = `${symbol}:${item.quoteSymbol === undefined ? '' : item.quoteSymbol === null ? '-' : item.quoteSymbol.trim().toUpperCase()}`;
        if (!seen.has(key)) seen.set(key, { symbol, quoteSymbol: item.quoteSymbol });
    }
    const all = [...seen.entries()];
    // Filas con listado ya resuelto (watchlist) o sin listado verificado
    // (null explícito): salen ya, sin esperar a resolver las demás.
    const resolved = Promise.all(
        all.filter(([, item]) => item.quoteSymbol !== undefined).map(async ([key, item]) => [
            key,
            await withinItemBudget(
                item.quoteSymbol ? fetchTargetsBounded(item.quoteSymbol, remainingMs) : Promise.resolve(noListingTargets()),
                remainingMs(),
            ),
        ] as const),
    );
    // Filas sin listado (cartera): UNA llamada agregada de basics para
    // todas, no un basics por fila. El basics individual reintenta con
    // techos 4 s + 12 s (arranque en frío del master): dentro del
    // presupuesto de fila (6,5 s) la fila caía a «no disponible» aunque
    // la ficha —que ya trae el listado resuelto, sin basics en su
    // presupuesto— sí enseñara el consenso: N/D en Posiciones y cifra en la ficha para
    // la misma empresa. El agregado tiene tope propio de 4 s y su
    // gasto se descuenta del mismo reloj del lote.
    const unresolved = (async () => {
        const pending = all.filter(([, item]) => item.quoteSymbol === undefined);
        if (pending.length === 0) return [];
        // Un rechazo del agregado degrada a la vía por fila (null),
        // nunca tumba el lote entero: las filas con listado ya
        // resuelto no dependen de esta lectura.
        const basicsBySymbol = await getResearchCompaniesBasics(
            [...new Set(pending.map(([, item]) => item.symbol))],
        ).catch(() => null);
        return Promise.all(pending.map(async ([key, item]) => {
            if (basicsBySymbol === null) {
                // Agregado no disponible (backend antiguo/caído en un
                // despliegue escalonado): vía por fila de siempre,
                // acotada al margen que quede del lote.
                return [key, await withinItemBudget(
                    getListingAnalystTargets(item.symbol), remainingMs(),
                )] as const;
            }
            const listing = quoteSymbolFor(basicsBySymbol[item.symbol] ?? null, item.symbol);
            return [key, listing
                ? await withinItemBudget(fetchTargetsBounded(listing, remainingMs), remainingMs())
                : noListingTargets()] as const;
        }));
    })();
    const entries = [...await resolved, ...await unresolved];
    return Object.fromEntries(entries);
}

/**
 * `promise` con el presupuesto por fila del lote: si no llega, la fila
 * resuelve «no disponible» con motivo de fallo de lectura (la celda pinta
 * su guion/N/D con ese motivo, no «sin objetivos», que afirmaría otra
 * cosa). La lectura cortada sigue en vuelo y calienta la caché del
 * backend para la siguiente carga. El temporizador se limpia siempre.
 */
function withinItemBudget(
    promise: Promise<ListingAnalystTargets | null>,
    budgetMs: number = ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS,
): Promise<ListingAnalystTargets | null> {
    if (budgetMs < 500) return Promise.resolve(unavailableTargets());
    let timer: ReturnType<typeof setTimeout> | undefined;
    return Promise.race([
        // Un rechazo de UNA fila (basics, red) degrada solo esa fila a
        // «no disponible» con reintento: sin esta guarda el Promise.all
        // del lote rechazaba entero y todas las filas caían a N/D
        // aunque el resto del consenso ya hubiera llegado.
        promise.catch(() => unavailableTargets()),
        new Promise<ListingAnalystTargets>((resolve) => {
            timer = setTimeout(() => resolve(unavailableTargets()), budgetMs);
        }),
    ]).finally(() => {
        if (timer) clearTimeout(timer);
    });
}
