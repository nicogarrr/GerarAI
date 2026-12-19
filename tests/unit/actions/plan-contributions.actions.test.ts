import { describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ auth: vi.fn(), request: vi.fn(), revalidate: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.auth }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));
vi.mock('next/cache', () => ({ revalidatePath: mocks.revalidate }));
import { addPlanContribution, deletePlanContribution, getPlan, getPlanDrift } from '@/lib/actions/plan.actions';

describe('aportaciones del plan (server actions)', () => {
    it('registra la aportación con la divisa en mayúsculas y refresca /plan', async () => {
        mocks.auth.mockResolvedValue({ id: 'u' }); mocks.request.mockResolvedValue({ id: 1 });
        expect(await addPlanContribution({ date: '2026-10-01', amount: 300, currency: 'eur', note: 'octubre' })).toEqual({ ok: true });
        expect(mocks.request).toHaveBeenCalledWith('/api/plan/contributions', {
            method: 'POST', body: '{"date":"2026-10-01","amount":300,"currency":"EUR","note":"octubre","kind":"contribution"}',
        });
        expect(mocks.revalidate).toHaveBeenCalledWith('/plan');
        // La misma cifra vive en el historial de Cartera y en Inicio.
        expect(mocks.revalidate).toHaveBeenCalledWith('/portfolio');
        expect(mocks.revalidate).toHaveBeenCalledWith('/inicio');
    });
    it('registra una retirada con kind withdrawal', async () => {
        mocks.auth.mockResolvedValue({ id: 'u' }); mocks.request.mockResolvedValue({ id: 2 });
        expect(await addPlanContribution({ date: '2026-10-02', amount: 50, currency: 'EUR', kind: 'withdrawal' })).toEqual({ ok: true });
        expect(mocks.request).toHaveBeenCalledWith('/api/plan/contributions', {
            method: 'POST', body: '{"date":"2026-10-02","amount":50,"currency":"EUR","note":"","kind":"withdrawal"}',
        });
    });
    it('un rechazo del backend vuelve como mensaje, no como excepción', async () => {
        mocks.auth.mockResolvedValue({ id: 'u' }); mocks.request.mockRejectedValueOnce(new Error('400'));
        const result = await addPlanContribution({ date: '2026-10-01', amount: 300, currency: 'EUR' });
        expect(result.ok).toBe(false);
    });
    it('borra por id entero y rechaza ids raros sin llamar al backend', async () => {
        mocks.auth.mockResolvedValue({ id: 'u' }); mocks.request.mockReset(); mocks.request.mockResolvedValue(undefined);
        expect(await deletePlanContribution(7)).toEqual({ ok: true });
        expect(mocks.request).toHaveBeenCalledWith('/api/plan/contributions/7', { method: 'DELETE' });
        mocks.request.mockClear();
        expect((await deletePlanContribution(1.5)).ok).toBe(false);
        expect((await deletePlanContribution(-1)).ok).toBe(false);
        expect(mocks.request).not.toHaveBeenCalled();
    });
});


describe('drift del plan sin plan configurado', () => {
    it('la vista previa con la cartera real llega tal cual, no como null', async () => {
        // El backend sin plan devuelve plan_exists:false CON valor y pesos
        // reales (status sin_plan); PlanView los pinta en la guía de
        // creación. Anularlo como el stub de getPlan dejaba la vista
        // previa inalcanzable en producción.
        const preview = {
            plan_exists: false, status: 'sin_plan', base_currency: 'EUR',
            portfolio_value_base: 2000, cash_base: 1000,
            current_weights: { 'ticker:AAPL': 50, 'asset_class:Cash': 50 },
            deviations: [], suggestions: [],
        };
        mocks.auth.mockResolvedValue({ id: 'u' });
        mocks.request.mockResolvedValue(preview);
        expect(await getPlanDrift()).toEqual(preview);
        expect(mocks.request).toHaveBeenCalledWith('/api/plan/drift');
    });

    it('getPlan sí sigue normalizando su stub sin plan a null', async () => {
        mocks.auth.mockResolvedValue({ id: 'u' });
        mocks.request.mockResolvedValue({ plan_exists: false });
        expect(await getPlan()).toBeNull();
    });
});
