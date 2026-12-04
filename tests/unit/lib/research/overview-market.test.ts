import { describe, expect, it } from 'vitest';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { AppError } from '@/lib/types/errors';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { overviewLivePrice, readOverviewMarket } from '@/lib/research/overview-market';

const snap = (quote: unknown) => ({ ticker: 'KO', quote }) as unknown as CompanyMarketSnapshot;

describe('readOverviewMarket', () => {
    it('market ok => offline false con el mismo snapshot', async () => {
        const s = snap({ price: 61.2 });
        await expect(readOverviewMarket(Promise.resolve(s), isBackendUnavailableError)).resolves.toEqual({ offline: false, market: s });
    });
    it('caida reconocida del motor (EXTERNAL_API_ERROR y 5xx de research) => offline true', async () => {
        await expect(readOverviewMarket(Promise.reject(new AppError('caido', 'EXTERNAL_API_ERROR', 502)), isBackendUnavailableError)).resolves.toEqual({ offline: true });
        await expect(readOverviewMarket(Promise.reject(new AppError('5xx', 'RESEARCH_API_ERROR', 503)), isBackendUnavailableError)).resolves.toEqual({ offline: true });
    });
    it('4xx, auth o error de programacion se RELANZAN (no se rebajan a offline)', async () => {
        const e4 = new AppError('no existe', 'RESEARCH_API_ERROR', 404);
        await expect(readOverviewMarket(Promise.reject(e4), isBackendUnavailableError)).rejects.toBe(e4);
        const bug = new TypeError('bug');
        await expect(readOverviewMarket(Promise.reject(bug), isBackendUnavailableError)).rejects.toBe(bug);
    });
    it('usa el predicado inyectado y le pasa el error original', async () => {
        const err = new Error('x');
        const seen: unknown[] = [];
        await readOverviewMarket(Promise.reject(err), (e) => { seen.push(e); return true; });
        expect(seen).toEqual([err]);
    });
});

describe('overviewLivePrice', () => {
    it('devuelve el precio real del market', () => {
        expect(overviewLivePrice(snap({ price: 61.2 }))).toBe(61.2);
    });
    it('sin quote, sin market o sin precio => null, nunca 0 ni un valor inventado', () => {
        expect(overviewLivePrice(snap(null))).toBeNull();
        expect(overviewLivePrice(snap({}))).toBeNull();
        expect(overviewLivePrice(null)).toBeNull();
        expect(overviewLivePrice(undefined)).toBeNull();
    });
    it('un precio 0 legitimo no se convierte en null', () => {
        expect(overviewLivePrice(snap({ price: 0 }))).toBe(0);
    });
});
