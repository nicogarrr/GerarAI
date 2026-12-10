import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const m = vi.hoisted(() => ({ refresh: vi.fn(), success: vi.fn(), showError: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ upsertPlan: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));

import { upsertPlan } from '@/lib/actions/plan.actions';
import PlanSetupDialog from '@/components/plan/PlanSetupDialog';

const upsert = vi.mocked(upsertPlan);

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

function openDialog(initial: Record<string, unknown> = {}) {
    render(<PlanSetupDialog initial={{ plan_exists: false, ...initial }} />);
    fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
}

function fillBasics() {
    fireEvent.change(screen.getByLabelText(/aportación mensual/i), { target: { value: '300' } });
    fireEvent.change(screen.getByLabelText(/horizonte/i), { target: { value: '25' } });
}

function submit() {
    fireEvent.submit(document.getElementById('plan-setup-form') as HTMLFormElement);
}

function fillRow(n: number, opts: { kind?: string; label?: string; pct?: string; band?: string }) {
    if (opts.kind) fireEvent.change(screen.getByLabelText(new RegExp(`^Categoría ${n}$`, 'i')), { target: { value: opts.kind } });
    if (opts.label !== undefined) {
        fireEvent.change(screen.getByLabelText(new RegExp(`^Objetivo ${n}$`, 'i')), { target: { value: opts.label } });
    }
    if (opts.pct !== undefined) fireEvent.change(screen.getAllByPlaceholderText('%')[n - 1], { target: { value: opts.pct } });
    if (opts.band !== undefined) fireEvent.change(screen.getByLabelText(new RegExp(`^Banda.*${n}$`, 'i')), { target: { value: opts.band } });
}

describe('PlanSetupDialog validacion (lote 40)', () => {
    it('aportacion mensual no positiva -> error inline sin guardar', () => {
        openDialog();
        fireEvent.change(screen.getByLabelText(/aportación mensual/i), { target: { value: '0' } });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('horizonte «30,5» no se trunca a 30: solo enteros exactos (F388)', () => {
        openDialog();
        fillBasics();
        fireEvent.change(screen.getByLabelText(/horizonte/i), { target: { value: '30,5' } });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('horizonte fuera de 1-80 -> error inline', () => {
        openDialog();
        fillBasics();
        fireEvent.change(screen.getByLabelText(/horizonte/i), { target: { value: '81' } });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('porcentaje de objetivo fuera de 0-100 -> error inline', () => {
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tecnología', pct: '120' });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('banda por encima de 50 -> error inline', () => {
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tecnología', pct: '50', band: '60' });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('objetivos duplicados (misma dimension y etiqueta, sin distinguir mayusculas) -> error inline', () => {
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tech', pct: '50' });
        fireEvent.click(screen.getByRole('button', { name: /añadir/i }));
        fillRow(2, { kind: 'sector', label: 'tech', pct: '50' });
        submit();
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(upsert).not.toHaveBeenCalled();
    });

    it('una dimension sobreasignada (suma > 100) -> error con la dimension', () => {
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tech', pct: '60' });
        fireEvent.click(screen.getByRole('button', { name: /añadir/i }));
        fillRow(2, { kind: 'sector', label: 'Salud', pct: '60' });
        submit();
        expect(screen.getByRole('alert').textContent).toMatch(/sector/i);
        expect(upsert).not.toHaveBeenCalled();
    });

    it('rechazo del contrato de divisa -> aviso inline y dialogo abierto; otro codigo -> aviso generico', async () => {
        upsert.mockResolvedValueOnce({ ok: false, code: 'plan_currency_required_for_amount_change' } as never);
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tech', pct: '100' });
        submit();
        await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
        expect(m.success).not.toHaveBeenCalled();
        upsert.mockResolvedValueOnce({ ok: false, code: 'currency_unavailable' } as never);
        submit();
        await waitFor(() => expect(upsert).toHaveBeenCalledTimes(2));
        expect(screen.getByRole('alert')).toBeTruthy();
    });

    it('exito: toast, refresh del router y onSaved', async () => {
        upsert.mockResolvedValue({ ok: true } as never);
        const onSaved = vi.fn();
        render(<PlanSetupDialog initial={{ plan_exists: false }} onSaved={onSaved} />);
        fireEvent.click(screen.getByRole('button', { name: /configurar plan/i }));
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tech', pct: '100' });
        submit();
        await waitFor(() => expect(m.success).toHaveBeenCalled());
        expect(m.refresh).toHaveBeenCalled();
        expect(onSaved).toHaveBeenCalled();
        expect(upsert).toHaveBeenCalledWith(expect.objectContaining({
            monthly_contribution: 300,
            horizon_years: 25,
            target_allocations: [{ kind: 'sector', label: 'Tech', target_pct: 100, band_pct: 5 }],
        }));
    });

    it('un fallo del backend ofrece reintento via toast accionable', async () => {
        upsert.mockRejectedValue(new Error('fetch failed'));
        openDialog();
        fillBasics();
        fillRow(1, { kind: 'sector', label: 'Tech', pct: '100' });
        submit();
        await waitFor(() => expect(m.showError).toHaveBeenCalled());
        expect(m.success).not.toHaveBeenCalled();
    });
});
