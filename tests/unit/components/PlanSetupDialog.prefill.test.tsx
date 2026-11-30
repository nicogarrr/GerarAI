import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ upsertPlan: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import PlanSetupDialog from '@/components/plan/PlanSetupDialog';

const plan = {
    monthly_contribution: 300.5,
    start_date: '2026-01-10',
    horizon_years: 25,
    target_allocations: [
        { kind: 'ticker', label: 'AAPL', target_pct: 66.67, band_pct: 5 },
        { kind: 'sector', label: 'Tecnología', target_pct: 33.33, band_pct: 2.5 },
    ],
};

describe('PlanSetupDialog precarga', () => {
    it('precarga importes y porcentajes fraccionados en gramática es-ES', () => {
        render(<PlanSetupDialog initial={plan} />);
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        const monthly = screen.getByLabelText(/aportación mensual/i) as HTMLInputElement;
        expect(monthly.value).toBe('300,5');
        const inputs = screen.getAllByPlaceholderText('%') as HTMLInputElement[];
        expect(inputs.map((i) => i.value)).toEqual(['66,67', '33,33']);
        const bands = screen.getAllByPlaceholderText('Banda') as HTMLInputElement[];
        expect(bands.map((i) => i.value)).toEqual(['5', '2,5']);
    });
});

describe('PlanSetupDialog alta con contrato de divisa', () => {
    it('muestra el selector de divisa en el alta cuando el backend lo permite', () => {
        render(<PlanSetupDialog initial={{ plan_exists: false, currency_contract_enabled: true }} />);
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        expect(screen.getByLabelText(/divisa de la aportación/i)).toBeInTheDocument();
        expect(screen.queryByText(/divisa no registrada/i)).not.toBeInTheDocument();
    });

    it('oculta el selector en el alta cuando la capability está apagada', () => {
        render(<PlanSetupDialog initial={{ plan_exists: false, currency_contract_enabled: false }} />);
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        expect(screen.queryByLabelText(/divisa de la aportación/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/divisa no registrada/i)).not.toBeInTheDocument();
    });

    it('mantiene la nota legacy al editar un plan ya creado sin divisa', () => {
        render(<PlanSetupDialog initial={{ plan_exists: true, currency_contract_enabled: true, monthly_contribution: 500 }} />);
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        expect(screen.getByText(/divisa no registrada/i)).toBeInTheDocument();
    });
});

it('preserves a saved exchange-qualified SAN.MC target in the wider edit dialog', () => {
    render(<PlanSetupDialog triggerLabel="Editar plan" initial={{
        monthly_contribution: 300, start_date: '2026-10-28', horizon_years: 10,
        target_allocations: [{ kind: 'ticker', label: 'SAN.MC', target_pct: 100, band_pct: 5 }],
    }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Editar plan' }));
    expect(screen.getByLabelText('Objetivo 1')).toHaveValue('SAN.MC');
    expect(screen.getByLabelText(/aportación mensual/i)).toHaveValue('300');
    expect(screen.getByRole('dialog')).toHaveClass('sm:max-w-xl');
});
