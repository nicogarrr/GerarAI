import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    plan: vi.fn(), contributions: vi.fn(), drift: vi.fn(), split: vi.fn(), capability: vi.fn(), offline: vi.fn(),
}));
vi.mock('@/lib/actions/plan.actions', () => ({
    getPlan: m.plan, getPlanContributions: m.contributions, getPlanDrift: m.drift,
    getPlanContributionSplit: m.split, getPlanCurrencyContractEnabled: m.capability,
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'user-test' })) })); // sin mock, la página resuelve la sesión real contra MongoDB
vi.mock('@/lib/backend-offline', () => ({ isBackendUnavailableError: m.offline }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));
vi.mock('@/components/plan/PlanView', () => ({ default: () => null }));
vi.mock('@/components/system/BackendOffline', () => ({ default: () => null }));

import PlanPage, { generateMetadata } from '@/app/(root)/plan/page';
import PlanView from '@/components/plan/PlanView';
import { ObjetivosFireCard } from '@/components/plan/ObjetivosFireCard';
import BackendOffline from '@/components/system/BackendOffline';
import { PlanCachedView } from '@/components/plan/PlanCachedView';

type El = { type: unknown; props: Record<string, unknown> & { children?: unknown; fallback?: unknown } };

function findByType(node: unknown, type: unknown): El | null {
    if (!node || typeof node !== 'object') return null;
    const el = node as El;
    if (el.type === type) return el;
    // BackendOffline ya no cuelga de children: va en el `fallback` de
    // PlanCachedView (copia guardada si la hay, error honesto si no).
    const nested = [el.props?.children, el.props?.fallback];
    for (const child of nested.flatMap((n) => (Array.isArray(n) ? n : [n]))) {
        const found = findByType(child, type);
        if (found) return found;
    }
    return null;
}

beforeEach(() => {
    Object.values(m).forEach((fn) => { fn.mockReset(); });
    m.contributions.mockResolvedValue([]);
    m.drift.mockResolvedValue(null);
    m.split.mockResolvedValue(null);
    m.offline.mockReturnValue(false);
});

const props = async () => findByType(await PlanPage({ searchParams: Promise.resolve({}) }), PlanView)!.props;

describe('/plan: capability del contrato de divisa', () => {
    it('sin plan (getPlan -> null) lee la capability aparte y la pasa al alta', async () => {
        m.plan.mockResolvedValue(null);
        m.capability.mockResolvedValue(true);
        const p = await props();
        expect(m.capability).toHaveBeenCalledTimes(1);
        expect(p.currencyContractEnabled).toBe(true);
        expect(p.initialPlan).toBeNull();
    });

    it('sin plan y backend sin capability -> false', async () => {
        m.plan.mockResolvedValue(null);
        m.capability.mockResolvedValue(false);
        expect((await props()).currencyContractEnabled).toBe(false);
    });

    it('con plan que declara la capability usa la del plan y NO hace la lectura extra', async () => {
        m.plan.mockResolvedValue({ id: 1, currency_contract_enabled: true });
        const p = await props();
        expect(p.currencyContractEnabled).toBe(true);
        expect(m.capability).not.toHaveBeenCalled();
        expect(p.initialPlan).toEqual({ id: 1, currency_contract_enabled: true });
    });

    it('con plan sin capability (false, ausente o no booleana) -> false y sin lectura extra', async () => {
        for (const plan of [{ id: 1, currency_contract_enabled: false }, { id: 1 }, { id: 1, currency_contract_enabled: 'true' }]) {
            m.plan.mockResolvedValue(plan);
            m.capability.mockResolvedValue(true); // un true del endpoint extra no debe colarse
            expect((await props()).currencyContractEnabled).toBe(false);
        }
        expect(m.capability).not.toHaveBeenCalled();
    });

    it('pasa al PlanView aportaciones, desviación y reparto leídos', async () => {
        m.plan.mockResolvedValue({ id: 1 });
        m.contributions.mockResolvedValue([{ a: 1 }]);
        m.drift.mockResolvedValue({ d: 1 });
        m.split.mockResolvedValue({ s: 1 });
        const p = await props();
        expect(p.initialContributions).toEqual([{ a: 1 }]);
        expect(p.initialDrift).toEqual({ d: 1 });
        expect(p.initialSplit).toEqual({ s: 1 });
    });

    it('backend caído -> BackendOffline con reintento a /plan; otros errores se propagan', async () => {
        m.plan.mockImplementation(() => Promise.reject(new Error('down')));
        m.offline.mockReturnValue(true);
        const tree = await PlanPage({ searchParams: Promise.resolve({}) });
        const cached = findByType(tree, PlanCachedView)!;
        expect(cached.props.userId).toBe('user-test');
        const offline = findByType(tree, BackendOffline)!;
        expect(offline.props.retryHref).toBe('/plan');
        expect(offline.props.feature).toBe('plan.offlineFeature');
        m.offline.mockReturnValue(false);
        await expect(PlanPage({ searchParams: Promise.resolve({}) })).rejects.toThrow('down');
    });

    it('si la lectura extra de capability falla también se trata como caída/propaga', async () => {
        m.plan.mockResolvedValue(null);
        m.capability.mockImplementation(() => Promise.reject(new Error('cap down')));
        await expect(PlanPage({ searchParams: Promise.resolve({}) })).rejects.toThrow('cap down');
    });
});

it('metadata usa las traducciones de plan', async () => {
    expect(await generateMetadata()).toEqual({ title: 'plan.meta.title', description: 'plan.meta.description' });
});

describe('/plan: tarjeta FIRE con cobertura FX parcial', () => {
    const driftBase = {
        plan_exists: true, base_currency: 'EUR', portfolio_value_base: 10_000,
        deviations: [{ label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 }],
    };

    it('con FX incompleto no se pinta: ni progreso FIRE ni compras sobre el total parcial', async () => {
        m.plan.mockResolvedValue({ id: 1, monthly_contribution: 300, horizon_years: 20 });
        m.drift.mockResolvedValue({ ...driftBase, status: 'incomplete_fx', suggestions_blocked: true });
        const tree = await PlanPage({ searchParams: Promise.resolve({}) });
        expect(findByType(tree, ObjetivosFireCard)).toBeNull();
    });

    it('con drift sano la tarjeta recibe patrimonio y desviaciones', async () => {
        m.plan.mockResolvedValue({ id: 1, monthly_contribution: 300, horizon_years: 20 });
        m.drift.mockResolvedValue({ ...driftBase, status: 'ok', suggestions_blocked: false });
        const tree = await PlanPage({ searchParams: Promise.resolve({}) });
        const card = findByType(tree, ObjetivosFireCard);
        expect(card).not.toBeNull();
        expect(card!.props.patrimonio).toBe(10_000);
        expect(card!.props.deviations).toEqual(driftBase.deviations);
    });
});
