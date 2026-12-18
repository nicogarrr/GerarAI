import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'test' }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getStockQuote: vi.fn(), getStockValuationBasics: vi.fn() }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getResearchCompanyBasics: vi.fn() }));

import { getExtendedQuote, getExtendedQuotes } from '@/lib/actions/watchlist.actions';
import {
    EXTENDED_QUOTE_TIMEOUT_MS,
    EXTENDED_QUOTES_CONCURRENCY,
    EXTENDED_QUOTES_DEADLINE_MS,
} from '@/lib/watchlist/read-budget';

beforeEach(() => {
    vi.clearAllMocks();
});
afterEach(() => {
    vi.useRealTimers();
});

describe('cotización extendida: presupuesto acotado (sin amplificador)', () => {
    it('una lectura suelta lleva tope propio y no se reintenta tras timeout', async () => {
        m.request.mockResolvedValue({ ticker: 'MSFT', price: 1 });
        await expect(getExtendedQuote(' msft ')).resolves.toEqual({ ticker: 'MSFT', price: 1 });
        expect(m.request).toHaveBeenCalledWith('/api/companies/MSFT/extended-quote', {
            timeoutMs: EXTENDED_QUOTE_TIMEOUT_MS,
            retryOnTimeout: false,
        });
    });

    it('el lote no lanza todos los símbolos en paralelo: concurrencia acotada', async () => {
        const symbols = Array.from({ length: 20 }, (_, i) => `S${i}`);
        let inFlight = 0;
        let maxInFlight = 0;
        const releases: Array<() => void> = [];
        m.request.mockImplementation((path: string) => new Promise((resolve) => {
            inFlight += 1;
            maxInFlight = Math.max(maxInFlight, inFlight);
            releases.push(() => {
                inFlight -= 1;
                resolve({ ticker: path.split('/')[3], price: 1 });
            });
        }));

        const pending = getExtendedQuotes(symbols);
        // Solo la primera oleada sale; el resto espera turno.
        await vi.waitFor(() => expect(m.request).toHaveBeenCalledTimes(EXTENDED_QUOTES_CONCURRENCY));
        expect(maxInFlight).toBeLessThanOrEqual(EXTENDED_QUOTES_CONCURRENCY);

        let settled = false;
        void pending.then(() => { settled = true; });
        while (!settled) {
            releases.splice(0).forEach((release) => release());
            await new Promise((resolve) => setTimeout(resolve, 0));
        }
        const result = await pending;
        expect(Object.keys(result)).toHaveLength(20);
        expect(Object.values(result).every((quote) => quote !== null)).toBe(true);
        expect(maxInFlight).toBeLessThanOrEqual(EXTENDED_QUOTES_CONCURRENCY);
    });

    it('pasado el plazo total no se empieza ningún símbolo más y lo llegado se conserva', async () => {
        vi.useFakeTimers();
        const symbols = Array.from({ length: 20 }, (_, i) => `S${i}`);
        // Cada lectura tarda 3 s: oleadas a los 0/3/6 s (18 símbolos);
        // a los 9 s el plazo de 8 s ya venció y los 2 últimos no se piden.
        m.request.mockImplementation((path: string) => new Promise((resolve) => {
            setTimeout(() => resolve({ ticker: path.split('/')[3], price: 1 }), 3_000);
        }));

        const pending = getExtendedQuotes(symbols);
        await vi.advanceTimersByTimeAsync(EXTENDED_QUOTES_DEADLINE_MS + 3_000);
        const result = await pending;

        expect(m.request).toHaveBeenCalledTimes(18);
        expect(Object.values(result).filter((quote) => quote !== null)).toHaveLength(18);
        expect(result.S18).toBeNull();
        expect(result.S19).toBeNull();
        // El tope de la última oleada se recorta a lo que queda de plazo.
        const lastCall = m.request.mock.calls.at(-1);
        expect(lastCall?.[1]).toEqual({ timeoutMs: 2_000, retryOnTimeout: false });
    });
});
