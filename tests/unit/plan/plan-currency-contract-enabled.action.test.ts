import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.request }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.user }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));

import { getPlanCurrencyContractEnabled, getSavingsProjection } from '@/lib/actions/plan.actions';

beforeEach(() => {
    m.request.mockReset();
    m.user.mockReset();
    m.user.mockResolvedValue({ id: 'user-1' });
});

describe('getPlanCurrencyContractEnabled', () => {
    it('sin sesión no consulta al backend', async () => {
        m.user.mockImplementation(() => Promise.reject(new Error('unauthenticated')));
        await expect(getPlanCurrencyContractEnabled()).rejects.toThrow('unauthenticated');
        expect(m.request).not.toHaveBeenCalled();
    });

    it('currency_contract_enabled === true -> true, leyendo /api/plan', async () => {
        m.request.mockResolvedValue({ plan_exists: false, currency_contract_enabled: true });
        await expect(getPlanCurrencyContractEnabled()).resolves.toBe(true);
        expect(m.request).toHaveBeenCalledWith('/api/plan');
    });

    it('funciona con el stub sin plan: la capability viaja aunque plan_exists sea false', async () => {
        m.request.mockResolvedValue({ plan_exists: false, currency_contract_enabled: true });
        expect(await getPlanCurrencyContractEnabled()).toBe(true);
    });

    it.each([
        ['false', { currency_contract_enabled: false }],
        ['ausente', { plan_exists: false }],
        ['null', { currency_contract_enabled: null }],
        ['undefined', { currency_contract_enabled: undefined }],
        ['«true» como texto', { currency_contract_enabled: 'true' }],
        ['1', { currency_contract_enabled: 1 }],
        ['respuesta null', null],
        ['respuesta undefined', undefined],
    ])('%s -> false (solo el booleano true activa el contrato)', async (_label, record) => {
        m.request.mockResolvedValue(record);
        await expect(getPlanCurrencyContractEnabled()).resolves.toBe(false);
    });

    it('si el backend falla propaga el error (la página decide el estado offline)', async () => {
        m.request.mockImplementation(() => Promise.reject(new Error('down')));
        await expect(getPlanCurrencyContractEnabled()).rejects.toThrow('down');
    });
});

it('getSavingsProjection pasa una vista previa sin filtros o con todos los parámetros', async () => {
    m.request.mockResolvedValue({ points: [] });
    await getSavingsProjection();
    expect(m.request).toHaveBeenLastCalledWith('/api/plan/savings-projection');
    await getSavingsProjection({ monthly: 250, years: 10, currency: 'EUR', dividendYield: 2, inflation: 3 });
    expect(m.request).toHaveBeenLastCalledWith('/api/plan/savings-projection?monthly=250&years=10&currency=EUR&dividend_yield=2&inflation=3');
});
