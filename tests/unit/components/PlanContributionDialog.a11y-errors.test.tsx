import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const add = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/plan.actions', () => ({ addPlanContribution: add }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh() {}, push() {} }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import PlanContributionDialog from '@/components/plan/PlanContributionDialog';

async function open() {
    render(<PlanContributionDialog defaultAmount={null} defaultCurrency="EUR" />);
    fireEvent.click(screen.getByRole('button', { name: 'Registrar aportación' }));
    await screen.findByRole('button', { name: 'Guardar aportación' });
}
const amountInput = () => document.getElementById('contribution-amount') as HTMLInputElement;
const dateInput = () => document.getElementById('contribution-date') as HTMLInputElement;

beforeEach(() => add.mockReset());

describe('Aportación al plan: errores accesibles', () => {
    it('un importe vacío marca el importe, lo enlaza con el mensaje y le da el foco', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        const alert = await screen.findByRole('alert');
        expect(amountInput()).toHaveAttribute('aria-invalid', 'true');
        expect(amountInput().getAttribute('aria-describedby')).toBe(alert.id);
        expect(dateInput()).not.toHaveAttribute('aria-invalid');
        expect(amountInput()).toHaveFocus();
        expect(add).not.toHaveBeenCalled();
    });

    it('una fecha futura marca la fecha, no el importe', async () => {
        await open();
        fireEvent.change(amountInput(), { target: { value: '50' } });
        fireEvent.change(dateInput(), { target: { value: '2999-01-01' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await screen.findByRole('alert');
        expect(dateInput()).toHaveAttribute('aria-invalid', 'true');
        expect(dateInput()).toHaveFocus();
        expect(amountInput()).not.toHaveAttribute('aria-invalid');
    });

    it('un fallo de guardado no marca ningún campo y un throw muestra el aviso', async () => {
        add.mockResolvedValue({ get ok(): boolean { throw new Error('red'); } });
        await open();
        fireEvent.change(amountInput(), { target: { value: '50' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
        expect(amountInput()).not.toHaveAttribute('aria-invalid');
        expect(dateInput()).not.toHaveAttribute('aria-invalid');
    });

    it('corregir y reenviar quita la marca del campo', async () => {
        let release: (value: { ok: boolean }) => void = () => {};
        add.mockReturnValue(new Promise<{ ok: boolean }>((resolve) => { release = resolve; }));
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await screen.findByRole('alert');
        fireEvent.change(amountInput(), { target: { value: '50' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await waitFor(() => expect(add).toHaveBeenCalledTimes(1));
        expect(amountInput()).not.toHaveAttribute('aria-invalid');
        release({ ok: true });
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    });

    it('la fecha inválida enlaza su mensaje con aria-describedby', async () => {
        await open();
        fireEvent.change(amountInput(), { target: { value: '50' } });
        fireEvent.change(dateInput(), { target: { value: '2999-01-01' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        const alert = await screen.findByRole('alert');
        expect(dateInput().getAttribute('aria-describedby')).toBe(alert.id);
        expect(amountInput()).not.toHaveAttribute('aria-describedby');
    });

    it('un importe superior a 10 millones marca el importe, no la fecha', async () => {
        await open();
        fireEvent.change(amountInput(), { target: { value: '10000001' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await screen.findByRole('alert');
        expect(amountInput()).toHaveAttribute('aria-invalid', 'true');
        expect(amountInput()).toHaveFocus();
        expect(dateInput()).not.toHaveAttribute('aria-invalid');
    });

    async function expectCleanAfterReopen(close: () => void) {
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar aportación' }));
        await screen.findByRole('alert');
        close();
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: 'Registrar aportación' }));
        await screen.findByRole('button', { name: 'Guardar aportación' });
        expect(amountInput()).not.toHaveAttribute('aria-invalid');
        expect(amountInput()).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
    }

    it('Cancelar y reabrir no deja marca ni alerta huérfana', async () => {
        await expectCleanAfterReopen(() => fireEvent.click(screen.getByRole('button', { name: 'Cancelar' })));
    });

    it('Escape y reabrir no deja marca ni alerta huérfana', async () => {
        await expectCleanAfterReopen(() => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' }));
    });
});
