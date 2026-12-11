import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PlanView from '@/components/plan/PlanView';

const m = vi.hoisted(() => ({ refresh: vi.fn(), goal: vi.fn(), drift: vi.fn(), contributions: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh, push: vi.fn() }), usePathname: () => '/plan', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/plan.actions', () => ({ getPlan: m.goal, getPlanDrift: m.drift, getPlanContributions: m.contributions }));
vi.mock('@/components/plan/PlanSetupButton', () => ({ default: () => <button>Setup test action</button> }));
vi.mock('@/components/plan/PlanContributionButton', () => ({ default: () => <button>Contribution test action</button> }));
vi.mock('@/components/plan/DeleteContributionButton', () => ({ default: () => <button>Delete contribution test action</button> }));
const plan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 300, target_allocations: [] };
const age = '2026-12-01T12:00:00Z';

beforeEach(() => {
    vi.clearAllMocks();
    m.goal.mockResolvedValue(null);
    m.drift.mockResolvedValue(null);
    m.contributions.mockResolvedValue([]);
});

describe('cached plan uses only the dated snapshot', () => {
    it('removes all three mini-refreshes and empty/mutation CTAs, preserving full-page retry and read links', () => {
        const page = render(<PlanView initialPlan={plan} initialDrift={null} initialContributions={[{ id: 1, amount: 300, currency: 'EUR', date: '2026-11-30' }]} staleAt={age} />);
        expect(screen.getByText('Objetivo y asignación')).toBeVisible();
        expect(screen.getByText('Desviación de la cartera')).toBeVisible();
        expect(screen.getByRole('heading', { name: 'Aportaciones' })).toBeVisible();
        expect(screen.queryByRole('button', { name: /Refrescar|test action/ })).not.toBeInTheDocument();
        expect(screen.getAllByRole('link').some((link) => link.getAttribute('href') === '/portfolio')).toBe(true);
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(m.refresh).toHaveBeenCalledOnce();
        expect(m.goal).not.toHaveBeenCalled();
        expect(m.drift).not.toHaveBeenCalled();
        expect(m.contributions).not.toHaveBeenCalled();
        page.rerender(<PlanView initialPlan={null} initialDrift={null} initialContributions={[]} staleAt={age} />);
        expect(screen.queryByRole('button', { name: 'Setup test action' })).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeVisible();
    });

    it('keeps the live goal refresh and permits its setup CTA when the live GET reports no plan', async () => {
        render(<PlanView initialPlan={plan} initialDrift={null} initialContributions={[]} />);
        const [goalRefresh] = screen.getAllByRole('button', { name: 'Refrescar' });
        expect(screen.getAllByRole('button', { name: 'Refrescar' })).toHaveLength(3);
        fireEvent.click(goalRefresh);
        await waitFor(() => expect(m.goal).toHaveBeenCalledOnce());
        expect(await screen.findByText(/No hay plan de inversión configurado/)).toBeVisible();
        expect(screen.getAllByRole('button', { name: 'Setup test action' }).length).toBeGreaterThan(0);
    });
});
