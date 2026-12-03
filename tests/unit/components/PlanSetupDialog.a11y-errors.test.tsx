import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ upsertPlan: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import PlanSetupDialog from '@/components/plan/PlanSetupDialog';

async function open(initial: Record<string, unknown> = { plan_exists: false, monthly_contribution: 300 }) {
    render(<PlanSetupDialog initial={initial} />);
    fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
    await screen.findByRole('dialog');
}
const field = (id: string) => document.getElementById(id) as HTMLElement;
const save = () => fireEvent.submit(document.getElementById('plan-setup-form')!);

describe('Plan: errores accesibles', () => {
    it('aportación inválida: marca el campo, enlaza el aviso y le da el foco', async () => {
        await open();
        fireEvent.change(field('plan-monthly'), { target: { value: '0' } });
        save();
        const alert = await screen.findByRole('alert');
        expect(field('plan-monthly')).toHaveAttribute('aria-invalid', 'true');
        expect(field('plan-monthly').getAttribute('aria-describedby')).toBe(alert.id);
        expect(field('plan-monthly')).toHaveFocus();
        expect(field('plan-horizon')).not.toHaveAttribute('aria-invalid');
    });

    it('horizonte inválido marca el horizonte, no la aportación', async () => {
        await open();
        fireEvent.change(field('plan-horizon'), { target: { value: '99' } });
        save();
        await screen.findByRole('alert');
        expect(field('plan-horizon')).toHaveAttribute('aria-invalid', 'true');
        expect(field('plan-horizon')).toHaveFocus();
        expect(field('plan-monthly')).not.toHaveAttribute('aria-invalid');
    });

    it('divisa obligatoria sin elegir marca el selector de divisa', async () => {
        await open({ plan_exists: false, currency_contract_enabled: true, monthly_contribution: 300 });
        save();
        await screen.findByRole('alert');
        expect(field('plan-currency')).toHaveAttribute('aria-invalid', 'true');
        expect(field('plan-currency').getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
        expect(field('plan-currency')).toHaveFocus();
    });

    it('un segundo envío que falla por otra causa no arrastra la marca del primero', async () => {
        await open();
        fireEvent.change(field('plan-monthly'), { target: { value: '0' } });
        save();
        await screen.findByRole('alert');
        expect(field('plan-monthly')).toHaveAttribute('aria-invalid', 'true');
        fireEvent.change(field('plan-monthly'), { target: { value: '300' } });
        fireEvent.click(screen.getByRole('button', { name: /añadir/i }));
        fireEvent.change(screen.getByLabelText('Porcentaje objetivo 1'), { target: { value: '50' } });
        save();
        await waitFor(() => expect(screen.getByRole('alert').textContent).not.toMatch(/aportaci/i));
        expect(field('plan-monthly')).not.toHaveAttribute('aria-invalid');
        expect(field('plan-monthly')).not.toHaveAttribute('aria-describedby');
    });

    it('el foco va a la aportación aunque estuviera en otro campo', async () => {
        await open();
        fireEvent.change(field('plan-monthly'), { target: { value: '0' } });
        field('plan-horizon').focus();
        expect(field('plan-horizon')).toHaveFocus();
        save();
        await screen.findByRole('alert');
        expect(field('plan-monthly')).toHaveFocus();
    });

    async function expectCleanAfterReopen(close: () => void) {
        await open();
        fireEvent.change(field('plan-monthly'), { target: { value: '0' } });
        save();
        await screen.findByRole('alert');
        close();
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        await screen.findByRole('dialog');
        expect(field('plan-monthly')).not.toHaveAttribute('aria-invalid');
        expect(field('plan-monthly')).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
    }

    it('Cancelar y reabrir no deja marca ni alerta huérfana', async () => {
        await expectCleanAfterReopen(() => fireEvent.click(screen.getByRole('button', { name: 'Cancelar' })));
    });

    it('Escape y reabrir no deja marca ni alerta huérfana', async () => {
        await expectCleanAfterReopen(() => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' }));
    });
});
