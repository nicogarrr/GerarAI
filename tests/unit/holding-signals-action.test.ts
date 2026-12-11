import { beforeEach, describe, expect, it, vi } from 'vitest';

// Regresión contra el borrado del fallo: getHoldingSignals envolvia las dos
// lecturas en allSettled SIN banderas, y un 503 del motor de valores justos
// salia como { fairValues: {}, dca: {...} } sin error: la UI pintaba «Sin
// valor justo» en vez de «no se pudo cargar». Estas pruebas pasan por la
// action REAL (solo se mockean auth y la red): cada mitad declara su fallo
// sin arrastrar a la otra.

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })) }));

const researchRequest = vi.fn();
vi.mock('@/lib/research/client', () => ({ researchRequest: (...a: unknown[]) => researchRequest(...a) }));

import { getHoldingSignals } from '@/lib/actions/holding-signals.actions';

const DCA_PAYLOAD = {
    items: [
        { symbol: 'UBER', state: { level: 2, label: 'Zona de compra', status: 'active', signal_date: '2026-12-01', color: 'green', fg: 'white' } },
    ],
};
const FAIR_PAYLOAD = {
    items: {
        UBER: { value: 164.69, source: 'motor', label: 'DCF', as_of: '2026-12-10', currency: 'USD', publishable: true },
    },
};

function mockHalves(fair: { ok: unknown } | { err: Error }, dca: { ok: unknown } | { err: Error }) {
    researchRequest.mockImplementation((url: string) => {
        // El runner invoca el mock una vez sin argumentos al cerrar el test;
        // esa llamada fantasma no pertenece a la action y se resuelve vacía.
        if (typeof url !== 'string') return Promise.resolve({});
        const half = url.includes('/api/valuation/fair-value') ? fair : dca;
        return 'err' in half ? Promise.reject(half.err) : Promise.resolve(half.ok);
    });
}

describe('getHoldingSignals: fallo por mitad, nunca borrado', () => {
    beforeEach(() => researchRequest.mockReset());

    it('503 del motor de valores justos: fairValuesFailed=true y el DCA se conserva', async () => {
        mockHalves({ err: new Error('http_503') }, { ok: DCA_PAYLOAD });
        const result = await getHoldingSignals(['UBER']);
        expect(result.fairValuesFailed).toBe(true);
        expect(result.fairValues).toEqual({});
        expect(result.dcaFailed).toBe(false);
        expect(result.dca?.UBER?.level).toBe(2);
    });

    it('motor DCA caido: dcaFailed=true y los valores justos se conservan', async () => {
        mockHalves({ ok: FAIR_PAYLOAD }, { err: new Error('http_503') });
        const result = await getHoldingSignals(['UBER']);
        expect(result.dcaFailed).toBe(true);
        expect(result.dca).toBeNull();
        expect(result.fairValuesFailed).toBe(false);
        expect(result.fairValues.UBER?.value).toBe(164.69);
    });

    it('las dos mitades sanas: ninguna bandera', async () => {
        mockHalves({ ok: FAIR_PAYLOAD }, { ok: DCA_PAYLOAD });
        const result = await getHoldingSignals(['UBER']);
        expect(result.fairValuesFailed).toBe(false);
        expect(result.dcaFailed).toBe(false);
        expect(result.fairValues.UBER?.value).toBe(164.69);
        expect(result.dca?.UBER?.level).toBe(2);
    });
});
