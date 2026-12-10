// Los gatillos diferidos de /plan: el primer clic monta el diálogo real
// (chunk cargado con next/dynamic) ya abierto, sin cambiar el flujo.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: () => {}, push: () => {} }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ upsertPlan: vi.fn(), addPlanContribution: vi.fn() }));

import PlanSetupButton from '@/components/plan/PlanSetupButton';
import PlanContributionButton from '@/components/plan/PlanContributionButton';

describe('botones diferidos de /plan', () => {
    it('PlanContributionButton abre el diálogo real al primer clic', async () => {
        render(<PlanContributionButton defaultAmount={300} defaultCurrency="EUR" />);
        const trigger = screen.getByRole('button', { name: /Registrar aportación/ });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(trigger);
        await act(async () => { await vi.dynamicImportSettled(); });
        expect(await screen.findByRole('dialog')).toBeInTheDocument();
    });
    it('PlanSetupButton abre el diálogo real al primer clic', async () => {
        render(<PlanSetupButton />);
        const trigger = screen.getByRole('button', { name: /Configurar plan/ });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(trigger);
        await act(async () => { await vi.dynamicImportSettled(); });
        expect(await screen.findByRole('dialog')).toBeInTheDocument();
    });
});
