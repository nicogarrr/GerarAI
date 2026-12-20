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
import { mapDcaAbsences } from '@/lib/portfolio/holding-signals';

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

    it('sin nivel DCA: el motivo del motor viaja por símbolo y el ausente es not_tracked', async () => {
        // Antes el mapeo descartaba evaluation_status/reason y Cartera
        // pintaba «Sin nivel» para omitido, sin evaluar y fallido por igual.
        mockHalves({ ok: FAIR_PAYLOAD }, {
            ok: {
                items: [
                    { symbol: 'UBER', state: null, evaluation_status: 'skipped', evaluation_reason: 'historia_insuficiente' },
                    { symbol: 'BN', state: null, evaluation_status: 'job_failed', evaluation_reason: 'sin histórico' },
                ],
            },
        });
        const result = await getHoldingSignals(['UBER', 'BN', 'ASTS']);
        expect(result.dcaFailed).toBe(false);
        expect(result.dcaAbsences?.UBER).toEqual({ status: 'skipped', reason: 'historia_insuficiente' });
        expect(result.dcaAbsences?.BN).toEqual({ status: 'job_failed', reason: 'sin histórico' });
        expect(result.dcaAbsences?.ASTS).toEqual({ status: 'not_tracked', reason: null });
    });

    it('respuesta DCA con forma inválida: dcaFailed=true, no «sin nivel»', async () => {
        mockHalves({ ok: FAIR_PAYLOAD }, { ok: { items: 'no-es-una-lista' } });
        const result = await getHoldingSignals(['UBER']);
        expect(result.dca).toBeNull();
        expect(result.dcaFailed).toBe(true);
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

describe('mapDcaAbsences', () => {
    it('una fila con nivel nunca es ausencia; estado ausente degrada a never_run', () => {
        const out = mapDcaAbsences({
            items: [
                { symbol: 'CONNIVEL', state: { level: 2, label: '2X DCA' }, evaluation_status: 'evaluated' },
                { symbol: 'VIEJO', state: null },
                { symbol: 'RARO', state: null, evaluation_status: 'inventado' },
                { symbol: 'EVALUADO_SIN_NIVEL', state: null, evaluation_status: 'evaluated' },
            ],
        });
        expect(out.CONNIVEL).toBeUndefined();
        expect(out.VIEJO).toEqual({ status: 'never_run', reason: null });
        expect(out.RARO.status).toBe('unknown');
        expect(out.EVALUADO_SIN_NIVEL.status).toBe('unknown');
    });
});
