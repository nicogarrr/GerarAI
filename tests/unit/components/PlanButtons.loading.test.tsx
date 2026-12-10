// Pin del placeholder (NO-FAV del auditor sobre #7589): con el import del
// dialogo retenido, el clic deja el gatillo visible, deshabilitado y
// aria-busy; nunca un hueco. Revertir a loading: () => null mata este test.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const gates = vi.hoisted(() => {
    const make = () => {
        let release!: () => void;
        const promise = new Promise<void>((r) => { release = r; });
        return { promise, release: () => release() };
    };
    return { setup: make(), contribution: make() };
});

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: () => {}, push: () => {} }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ upsertPlan: vi.fn(), addPlanContribution: vi.fn() }));
vi.mock('@/components/plan/PlanSetupDialog', async () => {
    const { createElement } = await import('react');
    await gates.setup.promise;
    return { default: () => createElement('div', { role: 'dialog' }) };
});
vi.mock('@/components/plan/PlanContributionDialog', async () => {
    const { createElement } = await import('react');
    await gates.contribution.promise;
    return { default: () => createElement('div', { role: 'dialog' }) };
});

import PlanSetupButton from '@/components/plan/PlanSetupButton';
import PlanContributionButton from '@/components/plan/PlanContributionButton';

describe('placeholder mientras baja el chunk', () => {
    it('PlanSetupButton: gatillo visible, deshabilitado y aria-busy antes de resolver el import', async () => {
        render(<PlanSetupButton />);
        const trigger = screen.getByRole('button', { name: /Configurar plan/ });
        expect(trigger).toBeEnabled();
        fireEvent.click(trigger);
        const busy = screen.getByRole('button', { name: /Configurar plan/ });
        expect(busy).toBeDisabled();
        expect(busy).toHaveAttribute('aria-busy', 'true');
        await act(async () => { gates.setup.release(); await vi.dynamicImportSettled(); });
        expect(await screen.findByRole('dialog')).toBeInTheDocument();
    });
    it('PlanContributionButton: gatillo visible, deshabilitado y aria-busy antes de resolver el import', async () => {
        render(<PlanContributionButton defaultAmount={300} defaultCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /Registrar aportación/ }));
        const busy = screen.getByRole('button', { name: /Registrar aportación/ });
        expect(busy).toBeDisabled();
        expect(busy).toHaveAttribute('aria-busy', 'true');
        await act(async () => { gates.contribution.release(); await vi.dynamicImportSettled(); });
        expect(await screen.findByRole('dialog')).toBeInTheDocument();
    });
});
