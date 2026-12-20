'use server';

import { revalidatePath } from 'next/cache';

import type { TrackedAnalysisStatus } from '@/lib/tracked-analysis-status';
import type { components } from '@/lib/research/openapi.generated';
import { BACKEND_PAGE_SIZE, fetchAllBackendPages, type PaginatedBackendResponse } from '@/lib/paginated-backend';

import { qualifiedHistoricalMetrics, verifiedPortfolioHistory, type PortfolioSnapshotPoint } from '@/lib/portfolio-history';
import { verifiedRiskCount } from '@/lib/portfolio/risk-history';
import { deriveFactorScores } from '@/lib/portfolio/factor-scores';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import { requestCache } from '@/lib/cache/requestCache';
import { AppError, AuthorizationError, ValidationError } from '@/lib/types/errors';
import { sumCashByCurrency } from '@/lib/portfolio-cash';
import { partitionSettledRefreshes } from '@/lib/portfolio/refresh-settled';
import { importRejection, type ImportRejection } from '@/lib/portfolio/import-rejection';
import { transactionCurrencyCode } from '@/lib/portfolio/transaction-currency';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { sanitizeFinnhubQuote, sessionDateEt } from '@/lib/market/quote-freshness';
import { ledgerRejection } from '@/lib/portfolio/ledger-rejection';
import { aggregatedUnitCost, unverifiedCostBasis, type UnverifiedCostBasis } from '@/lib/portfolio/cartera-canonical';
import { allocationWeightBySymbol } from '@/lib/portfolio-allocation';
import { requestLocale } from '@/lib/research/backend-error-locale';
import { transactionFiltersQuery, type TransactionFilters } from '@/lib/portfolio/transaction-filters';

const FINNHUB_BASE_URL = 'https://finnhub.io/api/v1';
const FINNHUB_API_KEY = process.env.FINNHUB_API_KEY;

async function resolveUserId(requestedUserId?: string): Promise<string> {
    const user = await requireAuthenticatedUser();
    if (requestedUserId && requestedUserId !== user.id) {
        throw new AuthorizationError('Cannot access another user portfolio');
    }
    return user.id;
}

function invalidatePortfolioReads(userId: string): void {
    for (const suffix of ['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends', 'quality']) {
        requestCache.invalidate(`portfolio:${userId}:${suffix}`);
    }
}

async function getQuote(symbol: string) {
    try {
        if (!FINNHUB_API_KEY) return null;
        // Timeout por carrera y NO por signal: pasar `signal` al fetch
        // desactivaría la Data Cache de Next (revalidate: 60) y multiplicaría
        // las llamadas a Finnhub (cuota free compartida). Si Finnhub no
        // responde en 8s se devuelve null como cualquier otro fallo.
        const response = await Promise.race([
            fetch(
                `${FINNHUB_BASE_URL}/quote?symbol=${encodeURIComponent(symbol)}&token=${FINNHUB_API_KEY}`,
                { next: { revalidate: 60 } }
            ),
            new Promise<never>((_, reject) =>
                setTimeout(() => reject(new Error('Finnhub quote timeout (8s)')), 8_000)
            ),
        ]);
        if (!response.ok) return null;
        const quote = sanitizeFinnhubQuote(await response.json());
        if (!quote?.t || quote.c == null || quote.c <= 0) return null;
        return { c: quote.c, asOf: sessionDateEt(quote.t) };
    } catch (error) {
        // El simbolo llega del cliente: se pasa como argumento separado, nunca
        // dentro de la cadena de formato (CodeQL js/format-string).
        console.error('Error fetching quote for', symbol, error instanceof Error ? error.name : 'Error');
        return null;
    }
}

export type PortfolioHolding = {
    analysis?: TrackedAnalysisStatus | null;
    symbol: string;
    /** Nombre de la empresa: el ticker solo no dice qué se tiene. El
        backend ya lo manda (name) y el mapeo lo descartaba. */
    name?: string | null;
    quantity: number;
    /** Precio medio de coste; null si el backend no lo conoce (nunca 0). */
    avgPrice: number | null;
    costReviewMessage?: string | null;
    /** null = valoración en suspensión: no hay cotización actual que mostrar. */
    currentPrice: number | null;
    /** Motivo y fecha de la suspensión de valoración (p. ej. split sin precio post-split verificado). */
    valuationHold: { reason: string; effectiveDate: string | null } | null;
    /** Valor/coste/G/P en divisa base; null = dato ausente (sin precio, sin
     *  FX o sin base de coste), nunca un 0 inventado. La UI/PDF pinta N/D. */
    value: number | null;
    cost: number | null;
    gain: number | null;
    /** null sin coste positivo o sin G/P: no hay rendimiento que pintar. */
    gainPercent: number | null;
    nativeCurrency: string;
    baseCurrency: string;
    fxMissing: boolean;
    /** A3: sin cotización real (el precio es el de la última operación). */
    quoteMissing?: boolean;
    /** `last_sell` = el precio es una venta ejecutada y la G/P es una estimación observable. */
    pnlBasis?: 'last_sell' | null;
    /** Fecha de la operación usada como marca cuando `pnlBasis` no es null. */
    markDate?: string | null;
    /** G/P y coste en divisa nativa tal como los expone la API (null si no hay dato). */
    nativeGain: number | null;
    nativeCost: number | null;
    /**
     * Coste guardado que la conciliación IBKR no pudo verificar (null si el
     * coste verificado existe o no hay coste guardado). La fila lo muestra
     * etiquetado como «sin verificar»: nunca entra en totales, ganancia ni
     * rendimiento, que siguen siendo N/D sin base de coste verificada.
     */
    avgPriceUnverified?: number | null;
    nativeCostUnverified?: number | null;
    nativeGainUnverified?: number | null;
    /**
     * Procedencia de esa estimación (cost_unverified.basis del backend):
     * `trades_ledger` = derivada de las operaciones reales importadas;
     * `stored_snapshot` = extracto IBKR con unidad verificada. Viaja con
     * la cifra para etiquetarla como lo que es; antes se descartaba en
     * este mapeo y todo salía «sin verificar» a secas, igual el coste
     * calculado desde tus compras que el del extracto en revisión.
     */
    costUnverifiedBasis?: UnverifiedCostBasis | null;
    /** Divisa declarada de la estimación (no se asume la nativa). */
    costUnverifiedCurrency?: string | null;
    /** Acciones que cubre el ledger del que se derivó, si aplica. */
    costUnverifiedTradesQuantity?: number | null;
    /** G/P en base partida: efecto precio y efecto divisa (suman la G/P). */
    priceEffect?: number | null;
    fxEffect?: number | null;
    /** El valor en divisa base no está disponible (independiente del coste). */
    valueMissing: boolean;
    firstBuyDate: string | null;
    /** Fecha de la valoración de ESTA posición (la del resumen es la mínima de todas). */
    asOf?: string | null;
    /** Fuente y hora de registro del cierre que valora la posicion. */
    priceSource?: string | null;
    priceRegisteredAt?: string | null;
    holdingDays: number | null;
    fiscalBucket: 'corto_plazo' | 'largo_plazo' | null;
};

export type PortfolioSummary = {
    totalValue: number;
    /** Coste/G/P/rendimiento sobre posiciones valoradas; null si ninguna
     *  posición tiene base de coste válida (ausente, no cero). */
    totalCost: number | null;
    totalGain: number | null;
    totalGainPercent: number | null;
    /** Posiciones fuera de coste/ganancia/rendimiento por no tener valor o coste en base
     *  (sin precio, sin FX o en suspensión). Opcional: 0 si falta. */
    totalsExcluded?: number;
    holdings: PortfolioHolding[];
    /** Valor en renta variable (suma FIRMADA de posiciones), sin caja. */
    equityValue: number;
    /** Exposición bruta Σ|posición| del motor (misma cifra que Riesgo);
     *  null si el backend no la sirve: no se deriva del equity firmado. */
    grossExposureValue?: number | null;
    /** Caja total en divisa base. totalValue = equityValue + cash.
     *  Derivada del diccionario `cash` por moneda del backend. */
    cash: number;
    /** Saldos positivos y deudores separados, ya convertidos a divisa base. */
    cashAssets?: number;
    marginDebt?: number;
    baseCurrency: string;
    status: 'ok' | 'incomplete_fx' | 'incomplete_valuation';
    missingFx: Array<Record<string, unknown>>;
    /** Posiciones excluidas de los totales por valoración en suspensión (independiente de FX). */
    valuationHold: Array<{ ticker: string; reason: string; effective_date: string | null }>;
    /** Tipo (divisa base por unidad de divisa original) y fecha usados en cada conversion. */
    fxRates?: PortfolioFxRate[];
    cashAsOf?: string | null;
    positionsAsOf?: string | null;
    valuationDatesDiffer?: boolean;
    /** Instante (ISO, UTC) en que el backend calculó el total: dos totales distintos son dos valoraciones fechadas. */
    valuedAt?: string | null;
    quality?: PortfolioDataQuality | null;
    /** Variación de la última foto diaria (A20); null si no es comparable. */
    dailyChange?: {
        snapshotDate: string;
        previousDate: string;
        /** Fracción: 0,0123 = +1,23 %. */
        dailyReturn: number;
        amountBase: number;
        baseCurrency: string;
        pricingCoverage: components['schemas']['PortfolioDailyChangeOut']['pricing_coverage'];
        // Opcional durante el despliegue: los resúmenes anteriores no lo traen.
        coverageStatus?: components['schemas']['PortfolioDailyChangeOut']['coverage_status'];
        netExternalFlowBase: number;
        isToday: boolean;
    } | null;
    /** Rentabilidad titular MWRR/XIRR del tearsheet (misma cifra que
     *  Cartera); solo la rellena la sección de Inicio. null = sin tramo
     *  continuo calculable, nunca se sustituye por la ganancia/coste. */
    headlineReturn?: {
        xirr: number | null;
        startDate: string | null;
        endDate: string | null;
        /** Motivo del tearsheet cuando xirr es null (misma explicación que
         *  Cartera/Historial); days solo acompaña al tramo corto. */
        reason: string | null;
        days: number | null;
    } | null;
};

export type PortfolioFxRate = components['schemas']['PortfolioFxRateOut'];

type ResearchPortfolioTransaction = components['schemas']['PortfolioTransactionOut'];

/** Operación de la cartera tal cual la sirven getPortfolioTransactions y
 *  getPortfolioTransactionPage (mapeada del contrato del backend). Las tres
 *  vistas de movimientos (pestaña, tabla y diálogo de edición) la comparten:
 *  antes cada una declaraba su copia local del mismo tipo. */
export type PortfolioTransaction = {
    _id: string;
    symbol: string;
    type: 'buy' | 'sell';
    quantity: number;
    price: number;
    fees?: number;
    date: string;
    notes?: string;
    currency?: string;
};

type ResearchPortfolioPosition = components['schemas']['PortfolioPositionItemOut'];

type ResearchPortfolioSummaryResponse = components['schemas']['PortfolioSummaryOut'];

export async function addTransaction(
    userId: string,
    symbol: string,
    type: 'buy' | 'sell',
    quantity: number,
    price: number,
    date: Date,
    notes?: string,
    currency = 'USD',
    fees = 0,
    idempotencyKey?: string,
): Promise<{ success: boolean; error?: string }> {
    const canonicalUserId = await resolveUserId(userId);
    if (!Number.isFinite(quantity) || quantity <= 0 || !Number.isFinite(price) || price < 0) {
        throw new ValidationError('La cantidad debe ser positiva y el precio no puede ser negativo.');
    }
    if (!Number.isFinite(fees) || fees < 0) {
        throw new ValidationError('Las comisiones no pueden ser negativas.');
    }
    try {
        // El POST admite acciones de caja (dividend/interest/fee/cash_misc):
        // su contrato es PortfolioTransactionCreateOut, mas amplio que el del listado.
        await researchRequest<components['schemas']['PortfolioTransactionCreateOut']>('/api/portfolio/transactions', {
            method: 'POST',
            body: jsonBody({
                ticker: symbol.toUpperCase(),
                action: type,
                // Una venta manual mete el neto en la caja: antes la posición
                // desaparecía y el patrimonio caía como si el dinero se hubiera
                // perdido. El importador/batch no envía este flag.
                credit_cash: type === 'sell',
                quantity,
                price,
                trade_date: date.toISOString().slice(0, 10),
                notes: notes || null,
                currency: transactionCurrencyCode(currency),
                fees,
                idempotency_key: idempotencyKey,
            }),
        });
    } catch (error) {
        const rejection = ledgerRejection(error, 'save', await requestLocale());
        if (rejection) return { success: false, error: rejection };
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return { success: true };
}

export type SavePortfolioCashResult =
    | { ok: true; currency: string; balance: number }
    | { ok: false; message: string };

/** Saldos de caja por divisa (para precargar el diálogo, no para sumar en cliente). */
export async function getPortfolioCashBalances(): Promise<components['schemas']['CashBalanceOut'][]> {
    await requireAuthenticatedUser();
    return researchRequest<components['schemas']['CashBalanceOut'][]>('/api/portfolio/cash', { cache: 'no-store' });
}

/**
 * Fija el saldo de caja de una divisa (foto manual).
 *
 * No es una operación: el usuario lo usa para depósitos, retiradas, dividendos
 * no importados o para corregir el efectivo. Las ventas manuales desde la app
 * ya suman su neto automáticamente. La cifra alimenta resumen y riesgo.
 */
export async function savePortfolioCash(input: {
    currency: string;
    balance: number;
    asOf?: string;
}): Promise<SavePortfolioCashResult> {
    if (!Number.isFinite(input.balance)) {
        return { ok: false, message: 'El saldo debe ser un número.' };
    }
    try {
        const userId = await resolveUserId();
        const result = await researchRequest<components['schemas']['CashBalanceOut']>('/api/portfolio/cash', {
            method: 'PUT',
            body: jsonBody({
                currency: input.currency,
                balance: input.balance,
                as_of: input.asOf ?? null,
            }),
        });
        invalidatePortfolioReads(userId);
        revalidatePath('/portfolio');
        revalidatePath('/risk');
        revalidatePath('/plan');
        revalidatePath('/inicio');
        return { ok: true, currency: result.currency, balance: result.balance };
    } catch (error) {
        return {
            ok: false,
            message: error instanceof Error && error.message
                ? error.message
                : 'No se pudo guardar el saldo de caja.',
        };
    }
}

export async function getPortfolioTransactions(userId: string) {
    const canonicalUserId = await resolveUserId(userId);
    const raw = await cachedFetch(
        `portfolio:${canonicalUserId}:transactions`,
        () => fetchAllBackendPages(
            (page) => researchRequest<PaginatedBackendResponse<ResearchPortfolioTransaction>>(`/api/portfolio/transactions?page=${page}&page_size=${BACKEND_PAGE_SIZE}`, { fast: true }),
            (transaction) => String(transaction.id),
        ),
        15,
    );
    const transactions = raw;
    return transactions.map((transaction) => ({
        _id: String(transaction.id),
        symbol: transaction.ticker,
        type: transaction.action,
        quantity: transaction.quantity,
        price: transaction.price,
        fees: transaction.fees,
        date: transaction.trade_date,
        notes: transaction.notes ?? undefined,
        currency: transaction.currency,
        createdAt: transaction.created_at,
        updatedAt: transaction.updated_at,
    }));
}

export async function getPortfolioTransactionPage(userId: string, offset = 0, filters: TransactionFilters = {}) {
    // Sin binding: la llamada es el control de autorización (lanza si la
    // cartera pedida no es la del usuario autenticado); la página la sirve el
    // backend con la sesión.
    await resolveUserId(userId);
    const safeOffset = Number.isSafeInteger(offset) && offset >= 0 ? offset : 0;
    const page = await researchRequest<components['schemas']['PortfolioTransactionPageOut']>(
        `/api/portfolio/transactions/page?limit=50&offset=${safeOffset}${transactionFiltersQuery(filters)}`, { fast: true },
    );
    const items = page.items.map((transaction) => ({
        _id: String(transaction.id),
        symbol: transaction.ticker,
        type: transaction.action,
        quantity: transaction.quantity,
        price: transaction.price,
        fees: transaction.fees,
        date: transaction.trade_date,
        notes: transaction.notes ?? undefined,
        currency: transaction.currency,
        createdAt: transaction.created_at,
        updatedAt: transaction.updated_at,
    }));
    return { items, total: page.total, offset: safeOffset, filters };
}


/**
 * Tipos de cambio de la cartera para páginas que no cargan la cartera entera
 * (watchlist): misma lectura cacheada del resumen que usa Cartera, así el
 * objetivo de analistas de un ADR se convierte igual en las dos (auditoría
 * A9). Nunca rompe la página: sin cartera o con el motor caído devuelve una
 * lista vacía y la línea vuelve a la etiqueta «(ADR, USD)».
 */
export async function getPortfolioFxContext(userId: string): Promise<{ fxRates: PortfolioFxRate[]; baseCurrency: string | null }> {
    try {
        const canonicalUserId = await resolveUserId(userId);
        const summary = await cachedFetch(
            `portfolio:${canonicalUserId}:summary`,
            () => researchRequest<ResearchPortfolioSummaryResponse>('/api/portfolio/summary', { fast: true }),
            15,
        );
        return { fxRates: summary.fx_rates ?? [], baseCurrency: summary.base_currency || null };
    } catch {
        return { fxRates: [], baseCurrency: null };
    }
}

export async function getPortfolioSummary(userId: string): Promise<PortfolioSummary> {
    const canonicalUserId = await resolveUserId(userId);
    const [rawPositions, backendSummary, quality] = await Promise.all([
        cachedFetch(
            `portfolio:${canonicalUserId}:positions`,
            () => fetchAllBackendPages(
                (page) => researchRequest<PaginatedBackendResponse<ResearchPortfolioPosition>>(`/api/portfolio/positions?page=${page}&page_size=${BACKEND_PAGE_SIZE}`, { fast: true }),
                (position) => position.ticker,
            ),
            15,
        ),
        cachedFetch(
            `portfolio:${canonicalUserId}:summary`,
            () => researchRequest<ResearchPortfolioSummaryResponse>('/api/portfolio/summary', { fast: true }),
            15,
        ),
        getPortfolioDataQuality(canonicalUserId),
    ]);
    const positions = rawPositions;
    const holdings = positions.map((position): PortfolioHolding => {
        const held = Boolean(position.valuation_hold);
        const currentPrice = held ? null : position.market_price;
        const cost = position.cost_basis_base ?? null;
        const value = position.market_value_base ?? null;
        const gain = position.unrealized_pnl_base ?? null;
        const quoteUnit = chartPriceUnit(position.native_currency);
        const baseUnit = chartPriceUnit(position.base_currency);
        return {
            symbol: position.ticker,
            name: position.name ?? null,
            analysis: position.analysis,
            quantity: position.quantity,
            avgPrice: position.average_cost ?? null,
            costReviewMessage: position.cost_reconciliation && (position.cost_reconciliation.status !== 'ok' || position.average_cost == null) ? position.cost_reconciliation.message || 'Divisa del coste de IBKR sin verificar.' : null,
            currentPrice,
            valuationHold: position.valuation_hold ? { reason: position.valuation_hold.reason, effectiveDate: position.valuation_hold.effective_date } : null,
            value,
            cost,
            gain,
            gainPercent: cost !== null && cost > 0 && gain !== null ? (gain / cost) * 100 : null,
            nativeCurrency: position.native_currency,
            baseCurrency: position.base_currency,
            // Sin valor nativo no hay conversión que intentar. Un coste
            // desconocido no invalida un valor ya expresado en la base.
            fxMissing: !held && value === null && position.market_value_native != null
                && quoteUnit !== null && baseUnit !== null && quoteUnit.currency !== baseUnit.currency,
            quoteMissing: position.quote_missing === true,
            pnlBasis: position.pnl_basis ?? null,
            markDate: position.mark_date ?? null,
            nativeGain: position.unrealized_pnl_native ?? null,
            nativeCost: position.cost_basis_native ?? null,
            avgPriceUnverified: position.cost_unverified?.average_cost ?? null,
            nativeCostUnverified: position.cost_unverified?.cost_basis_native ?? null,
            nativeGainUnverified: position.cost_unverified?.unrealized_pnl_native ?? null,
            // Procedencia opcional del contrato: si un backend anterior
            // no la manda, queda null y la etiqueta es la genérica.
            costUnverifiedBasis: unverifiedCostBasis(
                (position.cost_unverified as { basis?: unknown } | null | undefined)?.basis,
            ),
            costUnverifiedCurrency: (position.cost_unverified as { currency?: string | null } | null | undefined)?.currency ?? null,
            costUnverifiedTradesQuantity: (position.cost_unverified as { trades_quantity?: number | null } | null | undefined)?.trades_quantity ?? null,
            priceEffect: position.pnl_price_effect_base ?? null,
            fxEffect: position.pnl_fx_effect_base ?? null,
            valueMissing: held || value === null,
            firstBuyDate: position.first_buy_date ?? null,
            asOf: position.as_of ?? null,
            priceSource: position.price_source ?? null,
            priceRegisteredAt: position.price_registered_at ?? null,
            holdingDays: position.holding_days ?? null,
            fiscalBucket: position.fiscal_bucket ?? null,
        };
    });
    const totalValue = backendSummary.total_value;
    // Coste y ganancia solo sobre las posiciones con valor Y coste en base conocidos:
    // el backend ya deja fuera del valor RV las que no tienen precio, FX o están en
    // suspensión (y un coste IBKR pendiente de revisión no es base fiable). Sumar su coste sin su ganancia diluía el rendimiento (coste 2.000,
    // ganancia 500 → +25 % en vez de +50 %) y descuadraba Cartera con /inicio.
    const valued = holdings.filter(
        (holding): holding is PortfolioHolding & { cost: number; gain: number } =>
            // Sin cotización no entra en NINGÚN agregado: la G/P estimada
            // por última venta (last_sell) vive solo en la fila, con su
            // etiqueta de estimación. Sumarla aquí la presentaba como
            // ganancia verificada de la cartera en carteras mixtas (IAW-06).
            !holding.valueMissing && !holding.quoteMissing && holding.cost !== null && holding.cost > 0
            && holding.gain !== null && !holding.costReviewMessage,
    );
    // Excluidas = posiciones ABIERTAS fuera del cálculo; una fila cerrada
    // (cantidad 0) no es posición y no infla el «excluidas N» del resumen.
    const openHoldings = holdings.filter((holding) => holding.quantity !== 0);
    const totalCost = valued.length > 0 ? valued.reduce((sum, holding) => sum + holding.cost, 0) : null;
    const totalGain = valued.length > 0 ? valued.reduce((sum, holding) => sum + holding.gain, 0) : null;
    return {
        totalValue,
        totalCost,
        totalGain,
        totalGainPercent: totalCost !== null && totalCost > 0 && totalGain !== null ? (totalGain / totalCost) * 100 : null,
        totalsExcluded: openHoldings.length - valued.filter((holding) => holding.quantity !== 0).length,
        // Sin valor conocido al final: null no ordena como si valiera 0.
        holdings: holdings.sort((a, b) =>
            a.value === null ? (b.value === null ? 0 : 1) : b.value === null ? -1 : b.value - a.value),
        equityValue: backendSummary.equity_value,
        grossExposureValue: backendSummary.gross_exposure_value ?? null,
        cashAssets: backendSummary.cash_assets_base,
        marginDebt: backendSummary.margin_debt_base,
        cash: sumCashByCurrency(backendSummary.cash),
        baseCurrency: backendSummary.base_currency,
        status: backendSummary.status,
        missingFx: backendSummary.missing_fx,
        valuationHold: backendSummary.valuation_hold ?? [],
        fxRates: backendSummary.fx_rates,
        cashAsOf: backendSummary.cash_as_of,
        positionsAsOf: backendSummary.data_as_of,
        valuationDatesDiffer: backendSummary.valuation_dates_differ,
        valuedAt: backendSummary.computed_at ?? null,
        quality,
        dailyChange: backendSummary.daily_change ? {
            snapshotDate: backendSummary.daily_change.snapshot_date,
            previousDate: backendSummary.daily_change.previous_date,
            dailyReturn: backendSummary.daily_change.daily_return,
            amountBase: backendSummary.daily_change.amount_base,
            baseCurrency: backendSummary.daily_change.base_currency,
            pricingCoverage: backendSummary.daily_change.pricing_coverage,
            coverageStatus: backendSummary.daily_change.coverage_status,
            netExternalFlowBase: backendSummary.daily_change.net_external_flow_base,
            isToday: backendSummary.daily_change.is_today,
        } : null,
    };
}

export type CompanyHoldingContext =
    | { status: 'held'; holding: PortfolioHolding; weightPercent: number | null; positionsAsOf: string | null }
    | { status: 'not_held' }
    | { status: 'error'; message: string };

/**
 * La posición real de UNA empresa para su ficha, sacada de la MISMA lectura
 * que la página de cartera (getPortfolioSummary, caché compartida): las cifras
 * no pueden divergir entre pantallas. El peso usa la regla del donut
 * «Distribución»: solo posiciones con valor conocido. Un fallo se devuelve
 * como error visible, nunca como «sin posición». La fecha es la de esta
 * posición: la del resumen es la más antigua de toda la cartera.
 */
export async function getCompanyHolding(ticker: string): Promise<CompanyHoldingContext> {
    const user = await requireAuthenticatedUser();
    try {
        const summary = await getPortfolioSummary(user.id);
        const symbol = ticker.trim().toUpperCase();
        // A24: Position no tiene unicidad (portfolio, company) y Cartera suma
        // TODAS las filas del tenant; la ficha cogia solo la primera fila
        // (find) y su cantidad/valor/peso quedaban por debajo de Cartera.
        // Se agregan las filas del mismo simbolo; si alguna esta en
        // suspension o sin valor, se declara ese estado para el conjunto
        // en vez de pintar la fila buena como si fuera toda la posicion.
        const rows = summary.holdings.filter((item) => item.symbol.toUpperCase() === symbol);
        if (rows.length === 0) return { status: 'not_held' };
        const first = rows[0];
        // Suma solo si TODAS las filas traen el dato: si falta en una, el
        // agregado es desconocido (null), no la suma parcial disfrazada.
        const sumKnown = (pick: (item: PortfolioHolding) => number | null): number | null =>
            rows.every((item) => pick(item) !== null)
                ? rows.reduce((sum, item) => sum + (pick(item) as number), 0)
                : null;
        const activeRows = rows.filter((item) => item.quantity !== 0);
        const holding: PortfolioHolding = rows.length === 1 ? first : {
            ...first,
            quantity: rows.reduce((sum, item) => sum + item.quantity, 0),
            value: sumKnown((item) => item.value),
            cost: sumKnown((item) => item.cost),
            gain: sumKnown((item) => item.gain),
            gainPercent: null,
            avgPrice: null,
            valueMissing: rows.some((item) => item.valueMissing),
            fxMissing: rows.some((item) => item.fxMissing),
            quoteMissing: rows.some((item) => item.quoteMissing),
            valuationHold: rows.find((item) => item.valuationHold)?.valuationHold ?? null,
            costReviewMessage: activeRows.find((item) => item.costReviewMessage)?.costReviewMessage ?? null,
            // La estimación sin verificar agregada solo existe si TODAS
            // las filas la traen con la misma procedencia y divisa: el
            // spread heredaba la de la primera fila como si fuera el
            // total de la posición agregada.
            avgPriceUnverified: null,
            nativeCostUnverified: activeRows.length > 0 && activeRows.every((item) => item.nativeCostUnverified != null)
                ? activeRows.reduce((sum, item) => sum + (item.nativeCostUnverified as number), 0)
                : null,
            nativeGainUnverified: activeRows.length > 0 && activeRows.every((item) => item.nativeGainUnverified != null)
                ? activeRows.reduce((sum, item) => sum + (item.nativeGainUnverified as number), 0)
                : null,
            // Procedencia solo si TODAS las filas abiertas en revisión
            // comparten la misma y ninguna verificada entra en la media:
            // si la cifra combina coste verificado y estimación, la
            // etiqueta honesta es la genérica «sin verificar» (la misma
            // que el aviso combinado del gráfico).
            costUnverifiedBasis: activeRows.length > 0
                && activeRows.every((item) => item.costReviewMessage)
                && activeRows.every((item) => item.costUnverifiedBasis && item.costUnverifiedBasis === activeRows[0].costUnverifiedBasis)
                ? activeRows[0].costUnverifiedBasis ?? null
                : null,
            costUnverifiedCurrency: activeRows.length > 0
                && activeRows.every((item) => item.costReviewMessage)
                && activeRows.every((item) => item.costUnverifiedCurrency && item.costUnverifiedCurrency === activeRows[0].costUnverifiedCurrency)
                ? activeRows[0].costUnverifiedCurrency ?? null
                : null,
            costUnverifiedTradesQuantity: activeRows.length > 0 && activeRows.every((item) => item.costUnverifiedTradesQuantity != null)
                ? activeRows.reduce((sum, item) => sum + (item.costUnverifiedTradesQuantity as number), 0)
                : null,
            asOf: rows.map((item) => item.asOf).filter(Boolean).sort()[0] ?? first.asOf ?? null,
        };
        if (rows.length > 1) {
            holding.gainPercent = holding.cost !== null && holding.cost > 0 && holding.gain !== null
                ? (holding.gain / holding.cost) * 100
                : null;
            // Precio medio con la misma regla que la línea del gráfico
            // (aggregatedUnitCost): filas abiertas, sin cortos, coste
            // efectivo por fila. Panel y gráfico enseñan la misma cifra
            // o la misma ausencia etiquetada, nunca una sí y otra no.
            const unitCost = aggregatedUnitCost(rows);
            holding.avgPrice = unitCost.avgPrice;
            holding.avgPriceUnverified = unitCost.avgPriceUnverified;
        }
        // Misma regla que el donut de cartera y el badge de la watchlist:
        // el coste pendiente de conciliación no excluye del peso; la
        // valoración suspendida sí. El denominador es la exposición bruta
        // Σ|posición| de buildAllocationSlices (la fuente canónica del
        // reparto), no el neto firmado: con un largo de 150 y un corto de
        // −50, Cartera/watchlist pintan 75 %/−25 % y la ficha dividía por
        // el neto (100) y pintaba 150 %/−50 %; con neto ≤ 0 ni pintaba
        // peso. Se suma el porcentaje de las filas del símbolo tal cual
        // lo reparte la función canónica, sin re-derivar la cifra.
        // Subconjunto canónico compartido (abiertas con valor conocido):
        // una fila cerrada con valor rancio diluía el denominador aquí y
        // en Inicio/watchlist pero no en Cartera. Posición cerrada del
        // todo (cantidad agregada 0): sin peso, nunca el de la fila rancia.
        const weightPercent = !holding.valueMissing && !holding.valuationHold && holding.quantity !== 0
            ? allocationWeightBySymbol(summary.holdings).get(symbol) ?? null
            : null;
        return { status: 'held', holding, weightPercent, positionsAsOf: holding.asOf ?? summary.positionsAsOf ?? null };
    } catch (error) {
        if (error instanceof AppError && [401, 403].includes(error.statusCode)) throw error;
        return { status: 'error', message: 'No se pudo cargar tu posición en esta empresa.' };
    }
}

// Actualizar transacción existente
export async function updateTransaction(
    userId: string,
    transactionId: string,
    symbol: string,
    type: 'buy' | 'sell',
    quantity: number,
    price: number,
    date: Date,
    notes?: string,
    currency = 'USD',
    fees?: number,
): Promise<{ success: boolean; error?: string }> {
    const canonicalUserId = await resolveUserId(userId);
    if (!Number.isFinite(quantity) || quantity <= 0 || !Number.isFinite(price) || price < 0) {
        throw new ValidationError('La cantidad debe ser positiva y el precio no puede ser negativo.');
    }
    if (fees !== undefined && (!Number.isFinite(fees) || fees < 0)) {
        throw new ValidationError('Las comisiones no pueden ser negativas.');
    }
    try {
        await researchRequest<ResearchPortfolioTransaction>(
            `/api/portfolio/transactions/${encodeURIComponent(transactionId)}`,
            {
                method: 'PUT',
                body: jsonBody({
                    ticker: symbol.toUpperCase(),
                    action: type,
                    quantity,
                    price,
                    trade_date: date.toISOString().slice(0, 10),
                    notes: notes || null,
                    currency: transactionCurrencyCode(currency),
                    // Omitido = el backend conserva la comisión registrada.
                    ...(fees !== undefined ? { fees } : {}),
                }),
            },
        );
    } catch (error) {
        const rejection = ledgerRejection(error, 'save', await requestLocale());
        if (rejection) return { success: false, error: rejection };
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return { success: true };
}

export async function deleteTransaction(userId: string, transactionId: string): Promise<{ success: boolean; error?: string }> {
    const canonicalUserId = await resolveUserId(userId);
    try {
        await researchRequest<void>(`/api/portfolio/transactions/${encodeURIComponent(transactionId)}`, {
            method: 'DELETE',
        });
    } catch (error) {
        // Borrar una compra que respalda una venta posterior → 409 del ledger.
        const rejection = ledgerRejection(error, 'delete', await requestLocale());
        if (rejection) return { success: false, error: rejection };
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return { success: true };
}

// Eliminar todas las transacciones de un símbolo (eliminar posición)
export async function deleteHolding(userId: string, symbol: string): Promise<{ success: boolean; error?: string }> {
    const canonicalUserId = await resolveUserId(userId);
    await researchRequest<void>(`/api/portfolio/holdings/${encodeURIComponent(symbol.toUpperCase())}`, {
        method: 'DELETE',
    });
    invalidatePortfolioReads(canonicalUserId);
    return { success: true };
}

// ============================================
// Funciones adicionales para Portfolio
// ============================================

export type PortfolioAnalyticsResult = {
    cagr: number | null;
    volatility_ann: number | null;
    max_drawdown: number | null;
    sharpe: number | null;
    sortino: number | null;
    var_95: number | null;
    cvar_95: number | null;
    win_rate: number | null;
    calmar: number | null;
    // null cuando la métrica que alimenta la banda no existe (sin historial,
    // sin cobertura). Un 0 es una medición; null es su ausencia.
    score_quality: number | null;
    score_growth: number | null;
    score_value: number | null;
    score_cagr3y: number | null;
    trading_days: number;
    start_date: string;
    end_date: string;
    alpha?: number | null;
    beta?: number | null;
    information_ratio?: number | null;
};

export type PortfolioPerformanceHistory = {
    dates: string[];
    nav: number[];
    /** Flujo externo neto por foto, alineado con dates/nav (explica saltos del total). */
    flows?: number[];
    daily_returns: number[];
    twr: number;
    start_date: string;
    end_date: string;
    /** Fecha de la base nueva tras una reconstrucción del TWR (la serie se reinicia ahí); null si no hay corte. */
    rebuild_reset_date?: string | null;
    /** Se omitieron fotos anteriores a la primera valoración continua verificable. */
    truncated_before?: boolean;
};

/**
 * Portfolio factor scores, 0-100.
 *
 * `null` means "not computable from what we have", and it is NOT the same as 0:
 * a 0 is a real measurement (a portfolio with no growth has 0 growth), while
 * null is the absence of the metric the score would come from. The distinction
 * used to be erased here: every missing tearsheet metric, a portfolio with no
 * holdings and a failed backend request all produced five zeros, so a backend
 * hiccup was displayed as "your portfolio scores 0/100" and a portfolio with no
 * history looked identical to a portfolio with terrible history.
 */
export type PortfolioScores = {
    quality: number | null;
    growth: number | null;
    value: number | null;
    dividend: number | null;
    cagr3y: number | null;
    analytics?: PortfolioAnalyticsResult;
    history?: PortfolioPerformanceHistory;
    /** La lectura falló (backend): distinto de «sin historial verificado»,
     *  que también devuelve los cinco factores a null. Sin esta marca la
     *  pestaña Factores pintaba cinco «sin datos» ante un error de carga. */
    loadError?: boolean;
    /** Observaciones de rentabilidad y valoraciones verificadas tras las
     *  bandas históricas; null cuando no se conocen. La interfaz las usa
     *  para decir cuánto historial falta, sin inventar el avance. */
    historyObservations?: number | null;
    historySnapshots?: number | null;
    /** Bandas históricas provisionales (historial < 30 sesiones, encogidas
     *  hacia 50): la UI las etiqueta, no las vende como firmes. */
    provisionalFactors?: boolean;
};

const NO_PORTFOLIO_SCORES = {
    quality: null,
    growth: null,
    value: null,
    dividend: null,
    cagr3y: null,
} as const satisfies Omit<PortfolioScores, 'analytics' | 'history'>;

// Obtener métricas reales del portfolio via quantstats-pro
export async function getPortfolioScores(userId: string): Promise<PortfolioScores> {
    const canonicalUserId = await resolveUserId(userId);

    try {
        const summary = await getPortfolioSummary(canonicalUserId);
        if (summary.holdings.length === 0) return { ...NO_PORTFOLIO_SCORES };

        // Scores 0-100 derivados de métricas reales del tearsheet
        // (GET /api/portfolio/tearsheet): bandas documentadas, sin inventos.
        // quality = consistencia (Sharpe/win_rate), growth = acumulado,
        // value = resiliencia (drawdown). Cada banda devuelve null cuando la
        // métrica que la alimenta no existe: un 0 seria una medición.
        const clamp100 = (v: number) => Math.max(0, Math.min(100, Math.round(v)));
        // Real dividend score: trailing-12M declared-dividend yield from
        // GET /api/portfolio/dividends (FMP-ingested records, provenance
        // attached). Linear band documented here: 0% yield -> 0, 6% -> 100.
        // Sin posiciones con dividendos ingeridos la puntuación es null, no 0:
        // un yield de 0% es un hecho ("no reparte") y "no lo sabemos" no lo es.
        // portfolio_yield es el yield de las posiciones CUBIERTAS: con la
        // mitad del valor sin datos, puntuarlo como si fuera de toda la
        // cartera inflaría el score. Se pondera por covered_value_fraction:
        // el resultado es el límite inferior del yield del libro completo
        // (lo desconocido no suma). Sin el campo (backend viejo) el yield
        // ya venía diluido sobre el valor total: fracción 1 es consistente.
        const [sheet, rawSnapshots, dividends] = await Promise.all([
            getPortfolioTearsheet(canonicalUserId),
            cachedFetch(
                `portfolio:${canonicalUserId}:snapshots`,
                () => fetchAllBackendPages(
                    (page) => researchRequest<PaginatedBackendResponse<PortfolioSnapshotPoint>>(`/api/portfolio/snapshots?page=${page}&page_size=${BACKEND_PAGE_SIZE}`, { fast: true }),
                    (snapshot) => snapshot.snapshot_date,
                ),
                15,
            ).catch(() => [] as PortfolioSnapshotPoint[]),
            cachedFetch<PortfolioDividendYields>(
                `portfolio:${canonicalUserId}:dividends`,
                () => researchRequest<PortfolioDividendYields>('/api/portfolio/dividends', { fast: true }),
                30,
            ).catch(() => null),
        ]);
        const snapshots = rawSnapshots;
        const history = verifiedPortfolioHistory(snapshots, summary.baseCurrency);
        let dividendScore: number | null = null;
        if (
            dividends &&
            dividends.coverage.positions_with_dividend_data > 0 &&
            dividends.portfolio_yield != null
        ) {
            const coveredFraction = dividends.coverage.covered_value_fraction ?? 1;
            dividendScore = clamp100(((dividends.portfolio_yield * coveredFraction) / 0.06) * 100);
        }
        // The tearsheet filters null returns. Never let that bridge incomplete
        // snapshots or display metrics computed over another unqualified period.
        const m = qualifiedHistoricalMetrics(snapshots, history, sheet?.metrics ?? null);
        const sharpe = m?.sharpe ?? null;
        const winRate = m?.win_rate ?? null;
        const maxDD = m?.max_drawdown ?? null;
        const cumulative = m?.cumulative_return ?? null;
        // Bandas históricas derivadas de las métricas reales con
        // encogimiento por historial corto (ver factor-scores): con
        // menos de 30 sesiones salen provisionales y etiquetadas en vez
        // de null —la pestaña enseñaba 1 de 5 indicadores teniendo
        // Sharpe/acumulado/caída reales—. Sin métrica o sin conteo
        // verificado siguen siendo null. Dividendos no depende de este
        // historial y el retorno acumulado es el hecho disponible.
        const factors = deriveFactorScores({
            sharpe,
            winRate,
            cumulative,
            maxDrawdown: maxDD,
            observations: verifiedRiskCount(m?.n_observations),
            snapshots: verifiedRiskCount(sheet?.trace?.n_snapshots),
        });
        const consistency = factors.quality;
        const growth = factors.growth;
        const value = factors.value;
        const data: PortfolioAnalyticsResult = {
            cagr: null, // No annualised return is provided by this endpoint.
            volatility_ann: null,
            max_drawdown: maxDD,
            sharpe,
            sortino: m?.sortino ?? null,
            var_95: null,
            cvar_95: null,
            win_rate: winRate,
            calmar: null,
            score_quality: consistency,
            score_growth: growth,
            score_value: value,
            score_cagr3y: null,
            trading_days: m?.periods_per_year ?? 252,
            start_date: '',
            end_date: '',
        };

        return {
            quality: data.score_quality ?? null,
            growth: data.score_growth ?? null,
            value: data.score_value ?? null,
            dividend: dividendScore,
            // Legacy transport key, not a 3Y CAGR. UI explicitly says cumulative.
            cagr3y: cumulative != null ? Math.round(cumulative * 10000) / 100 : null,
            analytics: data,
            history,
            historyObservations: verifiedRiskCount(m?.n_observations),
            historySnapshots: verifiedRiskCount(sheet?.trace?.n_snapshots),
            provisionalFactors: factors.provisional,
        };
    } catch (error) {
        console.error('Error getting portfolio scores:', error);
        return { ...NO_PORTFOLIO_SCORES, loadError: true };
    }
}

// Añadir posición rápida desde buscador
export async function quickAddPosition(
    userId: string,
    symbol: string,
    shares: number,
    price: number
): Promise<{ success: boolean; error?: string }> {
    await resolveUserId(userId);
    return addTransaction(userId, symbol, 'buy', shares, price, new Date());
}

// Obtener holdings con peso de portfolio
/**
 * Resultado de `refreshPortfolioHoldings`: lo que SE ESCRIBIÓ, no lo que se
 * pidió. Antes la acción devolvía el array de entrada con la forma del éxito
 * ante cualquier fallo y el componente pintaba «Precios actualizados» verde sin
 * haber escrito nada (con FINNHUB_API_KEY sin configurar no se escribía ni una
 * sola fila, porque `getQuote` devolvía null y el bucle hacía `return`).
 */
export type PortfolioPriceRefreshResult =
    | {
        /** Algún precio llegó al backend. `holdings` viene releído del servidor. */
        ok: true;
        /** Símbolos cuyo precio se escribió. */
        updated: string[];
        /** Símbolos sin cotización del proveedor (sin clave, error o respuesta vacía). */
        skipped: string[];
        /** Símbolos cuya ESCRITURA falló (red/5xx): ni escritos ni sin cotización. */
        failed: string[];
        holdings: PortfolioHolding[];
        /**
         * true = la relectura tras escribir falló: los precios SÍ se grabaron
         * pero `holdings` no refleja la escritura. Distinto de un fallo de
         * escritura: aquí el dato está en el servidor.
         */
        holdingsStale?: boolean;
    }
    | {
        /** No se escribió ningún precio: no hay nada que actualizar. */
        ok: false;
        updated: [];
        /** Símbolos sin cotización utilizable. */
        skipped: string[];
        /** Símbolos cuya escritura se intentó y falló. */
        failed: string[];
    };

/**
 * Actualiza los precios de las posiciones existentes contra el proveedor de
 * cotizaciones (PATCH /api/portfolio/prices) y relee el resumen.
 *
 * Los errores del backend YA NO se tragan: un 5xx o un fallo de red suben al
 * `showErrorToast` del componente en vez de devolver las posiciones intactas con
 * la apariencia del éxito.
 */
export async function refreshPortfolioHoldings(holdings: PortfolioHolding[]): Promise<PortfolioPriceRefreshResult> {
    const user = await requireAuthenticatedUser();
    const symbols = [...new Set(holdings.map((holding) => holding.symbol))];
    if (symbols.length === 0) {
        // Cartera vacía: no es un error. Antes se lanzaba ValidationError y en
        // producción Next oculta el mensaje de los errores de server action,
        // así que el usuario nuevo veía «El motor de análisis no responde».
        return { ok: true, updated: [], skipped: [], failed: [], holdings: [] };
    }

    // allSettled, no Promise.all: con all, si A se guardaba y B fallaba, la
    // promesa rechazaba ANTES de invalidar la caché - la escritura de A ya
    // estaba en el servidor pero la UI seguía sirviendo la caché vieja y el
    // usuario veía el error sin saber que algo sí se escribió.
    const settled = await Promise.allSettled(
        symbols.map(async (symbol) => {
            const quote = await getQuote(symbol);
            if (!quote?.c) return { symbol, written: false };
            await researchRequest('/api/portfolio/prices', {
                method: 'PATCH',
                body: jsonBody({ ticker: symbol, price: quote.c, as_of: quote.asOf }),
            });
            return { symbol, written: true };
        }),
    );
    const { updated, skipped, failed } = partitionSettledRefreshes(symbols, settled);

    if (updated.length === 0) {
        // Sin clave de proveedor, o con el proveedor caído, el bucle entero se
        // salta. Decirlo (ok: false) es lo único honesto: devolver las
        // posiciones de entrada hacía que el toast afirmara una actualización
        // que no ocurrió. Si hubo intentos de escritura fallidos, se declaran
        // aparte: no es lo mismo "sin cotización" que "no se pudo escribir".
        // Los simbolos vienen de las posiciones del cliente: argumentos
        // separados y acotados, nunca interpolados en la cadena de formato
        // (CodeQL js/format-string). El log no necesita la lista entera.
        console.error(
            'refreshPortfolioHoldings: precios escritos 0 de',
            skipped.length + failed.length,
            `(FINNHUB_API_KEY ${FINNHUB_API_KEY ? 'configurada' : 'sin configurar'})`,
            'sin cotizacion:',
            skipped.slice(0, 20),
            'escritura fallida:',
            failed.slice(0, 20),
        );
        return { ok: false, updated: [], skipped, failed };
    }

    // Con AL MENOS una escritura la caché queda obsoleta: invalidar SIEMPRE,
    // aunque otras escrituras hayan fallado.
    invalidatePortfolioReads(user.id);
    let refreshedHoldings: PortfolioHolding[];
    let holdingsStale = false;
    try {
        refreshedHoldings = (await getPortfolioSummary(user.id)).holdings;
    } catch (readError) {
        // Escritura OK + relectura KO no es un fallo de actualización: los
        // precios están grabados. Se declara la relectura fallida (con las
        // posiciones de entrada como último dato conocido) en vez de lanzar
        // un error que sugeriría que no se escribió nada.
        console.error('refreshPortfolioHoldings: escritura OK, relectura fallida:', readError);
        refreshedHoldings = holdings;
        holdingsStale = true;
    }
    return {
        ok: true,
        updated,
        skipped,
        failed,
        holdings: refreshedHoldings,
        holdingsStale,
    };
}

/**
 * «Actualizar todo»: invalida las lecturas cacheadas del usuario y las vuelve a
 * pedir al backend.
 *
 * NO fuerza cotizaciones nuevas. Los precios que devuelve el backend son los
 * últimos que grabó su propio pipeline; provocarlos es
 * `POST /api/portfolio/refresh-market`, que refresca el universo COMPLETO de
 * empresas del tenant (miles de símbolos, 6 en vuelo, 20 s por ticker) y tarda
 * minutos en una petición HTTP síncrona: cablearlo a un botón dejaría al
 * usuario mirando un spinner sin feedback y con el riesgo de que el proxy corte
 * la respuesta a los 15 s de `RESEARCH_TIMEOUTS.GLOBAL_MS`. Lo honesto aquí es
 * invalidar y releer, y decirlo.
 */
export async function updateAllPortfolioPrices(userId: string): Promise<{
    summary: PortfolioSummary;
    scores: PortfolioScores;
}> {
    const canonicalUserId = await resolveUserId(userId);
    // Sin esto, getPortfolioSummary/getPortfolioScores re-servían la caché de 15 s
    // y el botón pintaba exactamente los mismos números de siempre.
    invalidatePortfolioReads(canonicalUserId);
    const [summary, scores] = await Promise.all([
        getPortfolioSummary(canonicalUserId),
        getPortfolioScores(canonicalUserId),
    ]);

    return { summary, scores };
}

/**
 * Refresca las cotizaciones SOLO de las empresas con posiciones y relee la
 * cartera. El barrido del universo completo tarda minutos; este endpoint
 * acotado es apto para un botón. Si el proveedor no termina, el llamador
 * conserva las últimas lecturas guardadas y lo dice.
 */
export async function refreshPortfolioQuotes(userId: string): Promise<{
    summary: PortfolioSummary;
    scores: PortfolioScores;
}> {
    const canonicalUserId = await resolveUserId(userId);
    await researchRequest('/api/portfolio/refresh-quotes', {
        method: 'POST',
        timeoutMs: 55_000,
    });
    return updateAllPortfolioPrices(canonicalUserId);
}

/**
 * Dispara la descarga del Flex statement de IBKR (via IBKR_FLEX_TOKEN /
 * IBKR_FLEX_QUERY_ID) y la importación en el research backend.
 */
export async function importFromIBKR(userId: string): Promise<IBKRDownloadImportResult | ImportRejection> {
    const canonicalUserId = await resolveUserId(userId);
    let result: IBKRDownloadImportResult;
    try {
        result = await researchRequest<IBKRDownloadImportResult>('/api/portfolio/import/ibkr', {
            method: 'POST',
        });
    } catch (error) {
        const rejected = importRejection(error);
        if (rejected) return rejected;
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return result;
}

/**
 * Importa un Flex XML crudo (por si el usuario lo descarga a mano).
 */
export async function importIBKRXml(userId: string, xml: string): Promise<IBKRXmlImportResult | ImportRejection> {
    const canonicalUserId = await resolveUserId(userId);
    let result: IBKRXmlImportResult;
    try {
        result = await researchRequest<IBKRXmlImportResult>('/api/portfolio/import/ibkr/xml', {
            method: 'POST',
            body: jsonBody({ xml }),
        });
    } catch (error) {
        const rejected = importRejection(error);
        if (rejected) return rejected;
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return result;
}

/**
 * Importa un CSV de actividad de IBKR (symbol, quantity, price, date + action/fees/currency opcionales).
 */
export async function importIBKRCsv(userId: string, csv: string): Promise<IBKRCsvImportResult | ImportRejection> {
    const canonicalUserId = await resolveUserId(userId);
    let result: IBKRCsvImportResult;
    try {
        result = await researchRequest<IBKRCsvImportResult>('/api/portfolio/import/ibkr/csv', {
            method: 'POST',
            body: jsonBody({ csv }),
        });
    } catch (error) {
        const rejected = importRejection(error);
        if (rejected) return rejected;
        throw error;
    }
    invalidatePortfolioReads(canonicalUserId);
    return result;
}

// Tipos generados desde el OpenAPI del backend (response_model en la ruta);
// regenerar con `npx openapi-typescript data-engine/openapi.json`.
// El CSV de IBKR tiene su propio contrato en el backend (no devuelve
// positions_imported ni portfolio_snapshot_id: esos son del Flex XML).
export type IBKRCsvImportResult = components['schemas']['PortfolioIbkrCsvImportOut'];
// /import/ibkr devuelve el importado Flex o la variante not_configured
// (discriminado por status; response_model + exclude_unset en la ruta).
export type IBKRDownloadImportResult = components['schemas']['PortfolioIbkrImportOut'];

export type IBKRXmlImportResult = components['schemas']['PortfolioIbkrXmlImportOut'];

export type PortfolioTearsheetMetrics = components['schemas']['TearsheetMetricsOut'];

export type PortfolioTearsheet = components['schemas']['PortfolioTearsheetOut'];

/**
 * Tearsheet del portfolio (Sharpe, drawdown, win rate) desde los snapshots persistidos.
 * Variante tolerante para consumidores que prefieren null a fallar (PDF, scores):
 * degrada a null cuando el backend falla. El historial insuficiente NO pasa por
 * aquí como error: el endpoint responde 200 con métricas a null.
 */
export async function getPortfolioTearsheet(userId: string): Promise<PortfolioTearsheet | null> {
    try {
        return await getPortfolioTearsheetStrict(userId);
    } catch (error) {
        console.error('Error getting portfolio tearsheet:', error);
        return null;
    }
}

/**
 * Variante estricta para la página de cartera: propaga el fallo del backend
 * para que la página lo distinga del «sin historial» (que es una respuesta
 * 200 con métricas null) y lo muestre como error de carga real.
 */
export async function getPortfolioTearsheetStrict(userId: string): Promise<PortfolioTearsheet | null> {
    const canonicalUserId = await resolveUserId(userId);
    return cachedFetch(
        `portfolio:${canonicalUserId}:tearsheet`,
        () => researchRequest<PortfolioTearsheet>('/api/portfolio/tearsheet', { fast: true }),
        15,
    );
}

/**
 * Reconstrucción TWR del historial de cartera (A12, nuevas APIs): el
 * servicio existe en el backend (`TwrRebuildService`) pero no tenía ruta
 * HTTP, así que el Historial mostraba Sharpe, caída máxima y días
 * positivos en N/D sin forma de reconstruir la serie. El plan es un
 * dry-run (no escribe); el apply solo aplica si la reconstrucción está
 * verificada y deja backup JSON antes de reemplazar las fotos.
 */
export type TwrRebuildPlan = {
    status: string;
    portfolio_id?: number | null;
    method?: string;
    scope?: string;
    reconstruction?: Record<string, unknown>;
    writes?: number;
    reason?: string;
    range?: { first: string; last: string };
    existing_snapshots_in_range?: number;
    existing_dates?: string[];
    existing_sources?: string[];
    rows_to_insert?: number;
    returns_linked?: number;
    preview?: Array<Record<string, unknown>>;
};

export type TwrRebuildResult = TwrRebuildPlan & {
    applied: boolean;
    backup_path?: string;
    deleted_snapshots?: number;
    inserted_snapshots?: number;
};

export async function getTwrRebuildPlan(userId: string): Promise<TwrRebuildPlan> {
    await resolveUserId(userId);
    return researchRequest<TwrRebuildPlan>('/api/portfolio/twr/rebuild/plan', { fast: true });
}

export async function applyTwrRebuild(userId: string): Promise<TwrRebuildResult> {
    const canonicalUserId = await resolveUserId(userId);
    const result = await researchRequest<TwrRebuildResult>('/api/portfolio/twr/rebuild', {
        method: 'POST',
    });
    if (result.applied) {
        invalidatePortfolioReads(canonicalUserId);
        revalidatePath('/portfolio');
    }
    return result;
}

// Tipos + fetcher para lib/actions/portfolio.actions.ts

// Tipos generados desde el OpenAPI del backend (response_model en la ruta);
// regenerar con `npx openapi-typescript data-engine/openapi.json`. El tipo
// manuscrito no contemplaba reason_code "valuation_hold" ni intrinsic con
// escenarios null.
export type PortfolioForecastScenario = components['schemas']['ForecastScenarioOut'];

export type PortfolioForecastCoveredScenario = components['schemas']['ForecastCoveredScenarioOut'];

export type PortfolioForecastPosition = components['schemas']['ForecastPositionOut'];

export type PortfolioForecastExcluded = components['schemas']['ForecastExcludedOut'];

export type PortfolioForecast = components['schemas']['PortfolioForecastOut'];

export async function getPortfolioForecast(): Promise<PortfolioForecast> {
  // Sin cache: la prevision depende de la ultima sincronizacion IBKR y de
  // las versiones vigentes de tesis/modelos, que cambian con cada sync.
  return researchRequest<PortfolioForecast>('/api/portfolio/forecast', { fast: true });
}

// Proyección mecánica de dividendos (idea 5 del listado 0-31: mes a mes, con
// retención de origen e IRPF). Toda cifra viene del endpoint determinista
// /api/portfolio/dividends/projection; los null del backend se propagan como
// null (N/D en pantalla), nunca como 0. Tipos generados desde el OpenAPI del
// backend (response_model en las dos rutas); regenerar con
// `npx openapi-typescript data-engine/openapi.json`.

export type DividendProjectionMonth = components['schemas']['DividendProjectionMonthOut'];

export type DividendProjectionFiscalYear = components['schemas']['DividendProjectionFiscalYearOut'];

export type DividendProjectionPosition = components['schemas']['DividendProjectionPositionOut'];

export type DividendProjectionDeclaredFuture = components['schemas']['DividendProjectionDeclaredFutureOut'];

export type PortfolioDividendYields = components['schemas']['PortfolioDividendYieldsOut'];

export type PortfolioDividendProjection = components['schemas']['PortfolioDividendProjectionOut'];

export type PortfolioWhatIf = components['schemas']['PortfolioWhatIfOut'];

/** Simulador «¿qué pasaría si…?»: una modificación desechable sobre la
 * cartera real. No persiste nada en el backend ni invalida lecturas. */
export async function simulatePortfolioWhatIf(input: {
    ticker: string;
    action: 'sell' | 'contribute';
    quantity: number;
    price?: number | null;
}): Promise<PortfolioWhatIf> {
    await requireAuthenticatedUser();
    if (!Number.isFinite(input.quantity) || input.quantity <= 0) {
        throw new ValidationError('La cantidad debe ser positiva.');
    }
    if (input.price != null && (!Number.isFinite(input.price) || input.price <= 0)) {
        throw new ValidationError('El precio debe ser positivo.');
    }
    return researchRequest<PortfolioWhatIf>('/api/portfolio/what-if', {
        method: 'POST',
        body: jsonBody({
            ticker: input.ticker.toUpperCase(),
            action: input.action,
            quantity: input.quantity,
            price: input.price ?? null,
        }),
    });
}

export type PortfolioWhatIfScenario = components['schemas']['PortfolioWhatIfScenarioOut'];

/** Choque divisa/concentración/tipos con atribución por posición, sin
 * persistir nada: qué posiciones explican el impacto y cuáles quedan sin
 * datos, comparado con el caso base (la cartera tal cual). */
export async function simulatePortfolioWhatIfScenario(input: {
    kind: 'currency' | 'concentration' | 'rates';
    shockPct?: number | null;
    currency?: string | null;
    shockPp?: number | null;
}): Promise<PortfolioWhatIfScenario> {
    await requireAuthenticatedUser();
    return researchRequest<PortfolioWhatIfScenario>('/api/portfolio/what-if/scenario', {
        method: 'POST',
        body: jsonBody({
            kind: input.kind,
            shock_pct: input.shockPct ?? null,
            currency: input.currency ? input.currency.toUpperCase() : null,
            shock_pp: input.shockPp ?? null,
        }),
    });
}

export async function getPortfolioDividendProjection(): Promise<PortfolioDividendProjection> {
  // Sin cache: la proyección depende de la última sincronización IBKR y de
  // los dividendos ingeridos, que cambian con cada sync.
  return researchRequest<PortfolioDividendProjection>('/api/portfolio/dividends/projection', { fast: true });
}

export type PortfolioDataQuality = components['schemas']['PortfolioDataQualityOut'];

export async function getPortfolioDataQuality(userId: string): Promise<PortfolioDataQuality | null> {
    const canonicalUserId = await resolveUserId(userId);
    try {
        return await cachedFetch(`portfolio:${canonicalUserId}:quality`,
            () => researchRequest<PortfolioDataQuality>('/api/portfolio/data-quality', { fast: true }), 15);
    } catch { return null; }
}

export type PortfolioDividendsSyncSummary = {
    companies: number;
    synced: number;
    unavailable: number;
};

/** Sincroniza los dividendos de las posiciones del tenant y relee las lecturas cacheadas.
 *  Devuelve el resumen del backend: A15 flujos, antes se tragaba y la UI
 *  celebraba «Dividendos sincronizados» aunque el proveedor no hubiera
 *  entregado ninguna empresa (unavailable = companies, synced = 0). */
export async function syncPortfolioDividends(userId: string): Promise<PortfolioDividendsSyncSummary> {
    const canonicalUserId = await resolveUserId(userId);
    const summary = await researchRequest<PortfolioDividendsSyncSummary>('/api/portfolio/dividends/sync', { method: 'POST' });
    invalidatePortfolioReads(canonicalUserId);
    return {
        companies: summary?.companies ?? 0,
        synced: summary?.synced ?? 0,
        unavailable: summary?.unavailable ?? 0,
    };
}

/** Noticia relacionada con un movimiento de cartera (mismo dia, sin atribucion causal). */
export type PortfolioMoveNews = {
    id: number;
    title: string;
    url: string;
    source: string;
    connector: string;
    published_at: string;
};

/** Un movimiento de una posicion: variacion de una sesion con cierres ajustados. */
export type PortfolioMoveItem = {
    ticker: string;
    /** Cantidad en cartera, como texto (Decimal del backend). */
    quantity: string;
    date: string;
    status: 'disponible' | 'sin datos' | 'hueco de sesión' | string;
    related_news: PortfolioMoveNews[];
    /** Cierres ajustados como texto; null cuando no hay par de sesiones verificable. */
    adjusted_close?: string | null;
    previous_adjusted_close?: string | null;
    previous_date?: string | null;
    price_change_pct?: number | null;
    return_basis?: string | null;
    price_source?: string | null;
    previous_price_source?: string | null;
    missing_sessions?: string[] | null;
};

export type PortfolioDigestThesisReview = {
    window_start: string;
    window_end: string;
    window_days: number;
    has_more: boolean;
    scan_limited: boolean;
    items: {
        alert_id: number;
        ticker: string;
        triggered_at: string;
        reason: 'official_filing_threshold_crossed';
        metric: string;
        observed: number;
        operator: '<' | '<=' | '>' | '>=' | '==' | '!=';
        threshold: number;
        unit: string | null;
        period: string | null;
        source: { url: string; type: string; published_at: string | null };
    }[];
};

/** Digest de movimientos de cartera: lo que se movio hoy y con que noticias. */
export type PortfolioMovesDigest = {
    status: 'disponible' | 'obsoleto' | 'sin datos' | string;
    date?: string | null;
    generated_at?: string | null;
    version?: string | null;
    coverage: 'completa' | 'parcial' | 'sin posiciones' | 'sin datos' | string;
    items: PortfolioMoveItem[];
    universe?: string | null;
    positions_sampled_at?: string | null;
    note?: string | null;
    /** Ventana de tesis independiente del cierre; opcional para backends anteriores. */
    thesis_review?: PortfolioDigestThesisReview;
};

/** GET /api/portfolio/moves: digest de movimientos de la cartera (solo lectura). */
export async function getPortfolioMoves(): Promise<PortfolioMovesDigest> {
    // Sin cache: el digest depende del ultimo cierre guardado y cambia cada dia.
    // Si el backend falla, lanza y la pagina lo degrada a aviso (lectura tolerante).
    return researchRequest<PortfolioMovesDigest>('/api/portfolio/moves', { fast: true });
}

/** Patrimonio financiero consolidado multibróker (GET /api/portfolio/wealth).
 * Los null del backend son SIN_DATOS y se pintan como N/D, nunca como 0. */
export type PortfolioWealth = {
    as_of: string;
    base_currency: string;
    label: string;
    disclaimer: string;
    wealth: {
        complete: boolean;
        equity_base: number | null;
        cash_assets_base: number | null;
        margin_debt_base: number | null;
        net_worth_base: number | null;
        /** Posiciones largas + caja positiva: denominador de liquidity_pct. */
        gross_assets_base?: number | null;
        manual_net_base?: number | null;
        personal_net_worth_base?: number | null;
        /** Caja positiva / activos brutos, en puntos porcentuales [0,100]. */
        liquidity_pct: number | null;
        cash_as_of_oldest?: string | null;
        cash_as_of_newest?: string | null;
        positions_as_of_oldest?: string | null;
        positions_as_of_newest?: string | null;
        positions_count: number;
        brokers_count: number;
        multi_broker_tickers: string[];
        concentration: {
            hhi: number | null;
            effective_positions: number | null;
            top_1_weight_pct: number | null;
            top_5_weight_pct: number | null;
        };
        by_broker: { label: string; value_base: number | null; weight_pct: number | null }[];
        by_currency: { label: string; value_base: number | null; weight_pct: number | null }[];
        by_sector: { label: string; value_base: number | null; weight_pct: number | null }[];
        note: string;
    };
    consolidated_positions: {
        ticker: string;
        name: string | null;
        sector: string | null;
        quantity: number | null;
        value_base: number | null;
        /** null = sin coste verificado (misma puerta que Cartera): G/P no disponible, nunca 0. */
        cost_base: number | null;
        unrealized_base: number | null;
        /** Puntos porcentuales sobre el coste (como gainPercent en Cartera). */
        unrealized_pct: number | null;
        weight_pct: number | null;
        brokers: { source: string; portfolio_name: string | null; quantity: number | null; value_base: number | null }[];
    }[];
    excluded_positions: { ticker: string; source: string; reason: string }[];
    rebalance: {
        status: string;
        note?: string;
        drift?: { kind: string; label: string; target_pct: number | null; current_pct: number | null; drift_pp: number | null; within_band: boolean }[];
        trades: {
            ticker: string; action: string; amount_base: number | null;
            fee_base: number | null; estimated_tax_base: number | null;
            estimated_days_to_trade: number | null; liquidity_status: string;
            brokers: string[];
        }[];
        totals?: {
            fees_base: number | null; estimated_tax_base: number | null;
            tax_status: string; cash_after_base: number | null;
            turnover_pct: number | null; buys_scaled_to_liquidity: boolean;
        };
    };
    income_forecast: {
        months: string[];
        monthly_dividends_base: (number | null)[];
        monthly_interest_base: number | null;
        cash_without_known_rate: { currency: string; source: string; balance_base: number | null }[];
        scenarios: Record<string, {
            dividend_cut_pct: number | null; rate_cut_bp: number | null;
            annual_dividends_base: number | null; annual_interest_base: number | null;
            annual_total_base: number | null;
        }>;
        dividend_complete: boolean;
        note: string;
    };
    decisions: {
        status: string;
        items: {
            transaction_id: number; ticker: string | null; action: string;
            trade_date: string; currency: string | null; alternative: string;
            status: string; reason?: string;
            difference_vs_alternative: number | null;
            dividends_since_trade?: number | null;
            price_stale?: boolean;
        }[];
        by_currency: {
            currency: string | null; comparable: number; beat_alternative: number;
            difference_vs_alternative: number | null; fees_paid: number | null;
        }[];
        sin_datos?: number;
        note?: string;
    };
};

/** X-ray declarativo (GET /api/portfolio/xray): misma evaluación para la
 * tarjeta de Cartera y la sección de Alertas. Solo lectura. */
export type PortfolioXray = components['schemas']['PortfolioXrayOut'];

export async function getPortfolioXray(): Promise<PortfolioXray> {
    await requireAuthenticatedUser();
    return researchRequest<PortfolioXray>('/api/portfolio/xray', { fast: true });
}

export async function getPortfolioWealth(params?: {
    feeFixedBase?: number;
    feeBps?: number;
    minTradeBase?: number;
    cashReservePct?: number;
}): Promise<PortfolioWealth> {
    await requireAuthenticatedUser();
    const query = new URLSearchParams();
    const entries: [string, number | undefined][] = [
        ['fee_fixed_base', params?.feeFixedBase],
        ['fee_bps', params?.feeBps],
        ['min_trade_base', params?.minTradeBase],
        ['cash_reserve_pct', params?.cashReservePct],
    ];
    for (const [key, value] of entries) {
        if (value !== undefined) {
            if (!Number.isFinite(value) || value < 0) {
                throw new ValidationError('Parámetro de rebalanceo no válido.');
            }
            query.set(key, String(value));
        }
    }
    const suffix = query.size ? `?${query.toString()}` : '';
    return researchRequest<PortfolioWealth>(`/api/portfolio/wealth${suffix}`, { fast: true });
}
