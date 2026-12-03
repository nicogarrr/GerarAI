import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { SplitTicket } from '@/components/paper-trading/SplitTicket';
import type { DemoStateView, SubmitSplit } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
const state = {} as DemoStateView;

function setup() {
    const submit = vi.fn().mockResolvedValue({ ok: true, outcome: 'filled', reason: null, state });
    render(
        <LocaleProvider locale="en">
            <SplitTicket submitSplit={submit as unknown as SubmitSplit} />
        </LocaleProvider>,
    );
    const symbol = screen.getByLabelText(/Symbol/);
    const nu = screen.getByLabelText(/^New shares/);
    const old = screen.getByLabelText(/for every old share/);
    const send = async () => { await act(async () => { fireEvent.submit(screen.getByRole('form')); }); };
    const executed = screen.getByLabelText(/^Split date/);
    return { submit, symbol, nu, old, executed, send };
}

function expectOnly(field: HTMLElement, others: HTMLElement[]) {
    const alert = screen.getByRole('alert');
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(field.getAttribute('aria-describedby')).toBe(alert.id);
    expect(field).toHaveFocus();
    for (const other of others) {
        expect(other).not.toHaveAttribute('aria-invalid');
        expect(other).not.toHaveAttribute('aria-describedby');
    }
}

describe('SplitTicket: errores de validación accesibles', () => {
    it('símbolo vacío marca el símbolo y le da el foco', async () => {
        const ui = setup();
        await ui.send();
        expectOnly(ui.symbol, [ui.nu, ui.old]);
        expect(ui.submit).not.toHaveBeenCalled();
    });

    it('razón 1:1 marca las acciones nuevas', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.nu, { target: { value: '1' } });
        await ui.send();
        expectOnly(ui.nu, [ui.symbol, ui.old]);
    });

    it('un valor antiguo no válido marca las acciones antiguas, no las nuevas', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.old, { target: { value: '0' } });
        await ui.send();
        expectOnly(ui.old, [ui.symbol, ui.nu]);
    });

    it('un valor nuevo no válido marca las acciones nuevas', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.nu, { target: { value: '1.5' } });
        await ui.send();
        expectOnly(ui.nu, [ui.symbol, ui.old]);
    });

    it('al editar cualquier campo el error y el enlace desaparecen', async () => {
        const ui = setup();
        await ui.send();
        fireEvent.change(ui.symbol, { target: { value: 'S' } });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(ui.symbol).not.toHaveAttribute('aria-invalid');
        expect(ui.symbol).not.toHaveAttribute('aria-describedby');
    });

    it('una razón nueva por encima del máximo marca las nuevas aunque las antiguas sean válidas', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.nu, { target: { value: '1001' } });
        await ui.send();
        expectOnly(ui.nu, [ui.symbol, ui.old, ui.executed]);
    });

    it('una razón antigua por encima del máximo marca las antiguas', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.old, { target: { value: '1001' } });
        await ui.send();
        expectOnly(ui.old, [ui.symbol, ui.nu, ui.executed]);
    });

    it('sin fecha marca la fecha y le da el foco', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.executed, { target: { value: '' } });
        await ui.send();
        expectOnly(ui.executed, [ui.symbol, ui.nu, ui.old]);
        expect(ui.submit).not.toHaveBeenCalled();
    });

    it('una fecha futura marca la fecha y le da el foco', async () => {
        const ui = setup();
        fireEvent.change(ui.symbol, { target: { value: 'SAN' } });
        fireEvent.change(ui.executed, { target: { value: '2999-01-01T10:00' } });
        await ui.send();
        expectOnly(ui.executed, [ui.symbol, ui.nu, ui.old]);
        expect(ui.submit).not.toHaveBeenCalled();
    });
});
