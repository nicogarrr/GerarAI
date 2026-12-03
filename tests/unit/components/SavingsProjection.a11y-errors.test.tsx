import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
const getPlan = vi.fn();
const getSavingsProjection = vi.fn();
vi.mock('@/lib/actions/plan.actions', () => ({ getPlan: (...args: unknown[]) => getPlan(...args), getSavingsProjection: (...args: unknown[]) => getSavingsProjection(...args) }));
vi.mock('@/components/plan/PlanSetupDialog', () => ({ default: () => <button>Editar mi plan</button> }));
vi.mock('next/link', () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }));
import SavingsProjection from '@/components/portfolio/SavingsProjection';

const scenario = { years: 20, annual_total_return: .05, contributed: 240000, terminal_value: 405804.49, simulated_return: 165804.49, terminal_value_today_money: 273093.84, annual_inflation: .02, terminal_dividend_yield: .03, terminal_annual_gross_dividend: 12174.13, terminal_monthly_gross_dividend_equivalent: 1014.51, net_dividend: null };
const projection = { plan_exists: true, preview: false, monthly_contribution: 1000, currency: 'EUR', horizon_years: 20, initial_capital: 0, portfolio_included: false, status: 'ok', scenarios: [scenario], assumptions: [] };
beforeEach(() => {
    getPlan.mockReset().mockResolvedValue({ plan_exists: true, monthly_contribution: 1000 });
    getSavingsProjection.mockReset().mockResolvedValue(projection);
});

async function ready() {
    render(<SavingsProjection />);
    await screen.findAllByText(/405.804,49/);
}
const simulate = () => fireEvent.click(screen.getByRole('button', { name: 'Simular sin guardar' }));
const markedOnly = (field: HTMLElement, others: HTMLElement[]) => {
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(field.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
    expect(field).toHaveFocus();
    for (const other of others) {
        expect(other).not.toHaveAttribute('aria-invalid');
        expect(other).not.toHaveAttribute('aria-describedby');
    }
};

describe('SavingsProjection: errores de campo accesibles', () => {
    it('un importe ambiguo marca la aportación y le da el foco', async () => {
        await ready();
        const monthly = screen.getByLabelText('Aportación mensual');
        fireEvent.change(monthly, { target: { value: '1,234' } });
        simulate();
        markedOnly(monthly, [screen.getByLabelText('Divisa de la aportación')]);
    });

    it('sin divisa marca el selector de divisa', async () => {
        getSavingsProjection.mockResolvedValue({ ...projection, status: 'currency_missing', currency: null, scenarios: [] });
        render(<SavingsProjection />);
        await screen.findByText(/no tiene divisa registrada/);
        simulate();
        markedOnly(screen.getByLabelText('Divisa de la aportación'), [screen.getByLabelText('Aportación mensual')]);
    });

    it('una aportación fuera de rango marca la aportación, no las hipótesis', async () => {
        await ready();
        fireEvent.change(screen.getByLabelText('Aportación mensual'), { target: { value: '2000000' } });
        simulate();
        markedOnly(screen.getByLabelText('Aportación mensual'), [screen.getByLabelText(/inflación/i)]);
    });

    it('una inflación fuera de rango abre las hipótesis, marca la inflación y le da el foco', async () => {
        await ready();
        fireEvent.change(screen.getByLabelText(/inflación/i), { target: { value: '500' } });
        simulate();
        await waitFor(() => expect(screen.getByLabelText(/inflación/i)).toHaveFocus());
        markedOnly(screen.getByLabelText(/inflación/i), [screen.getByLabelText('Aportación mensual')]);
        expect(screen.getByLabelText(/inflación/i).closest('details')).toHaveAttribute('open');
    });

    it('un rendimiento por dividendo fuera de rango marca el dividendo, no la inflación', async () => {
        await ready();
        fireEvent.change(screen.getByLabelText(/dividendo/i), { target: { value: '99' } });
        simulate();
        markedOnly(screen.getByLabelText(/dividendo/i), [screen.getByLabelText(/inflación/i)]);
    });

    it('una inflación ambigua marca la inflación y abre las hipótesis', async () => {
        await ready();
        fireEvent.change(screen.getByLabelText(/inflación/i), { target: { value: '1,234' } });
        simulate();
        await waitFor(() => expect(screen.getByLabelText(/inflación/i)).toHaveFocus());
        markedOnly(screen.getByLabelText(/inflación/i), [screen.getByLabelText('Aportación mensual'), screen.getByLabelText(/dividendo/i)]);
    });

    it('repetir el mismo error devuelve el foco al campo', async () => {
        await ready();
        const monthly = screen.getByLabelText('Aportación mensual');
        fireEvent.change(monthly, { target: { value: '1,234' } });
        simulate();
        await waitFor(() => expect(monthly).toHaveFocus());
        screen.getByRole('button', { name: 'Simular sin guardar' }).focus();
        simulate();
        await waitFor(() => expect(monthly).toHaveFocus());
    });

    it('un fallo de red no marca ningún campo', async () => {
        await ready();
        getSavingsProjection.mockRejectedValueOnce(new Error('x'));
        simulate();
        await screen.findByRole('alert');
        expect(screen.getByLabelText('Aportación mensual')).not.toHaveAttribute('aria-invalid');
        expect(screen.getByLabelText('Aportación mensual')).not.toHaveFocus();
    });
});
