import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { SubmitFx } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
import { FxTicket } from '@/components/paper-trading/FxTicket';

function setup() {
    const submitFx = vi.fn<SubmitFx>();
    render(<FxTicket submitFx={submitFx} />);
    const amount = screen.getByLabelText('Importe (EUR)');
    const rate = screen.getByLabelText(/^Tipo: 1 EUR/);
    const executed = screen.getByLabelText('Fecha');
    const send = async () => { await act(async () => { fireEvent.submit(screen.getByRole('form')); }); };
    return { submitFx, amount, rate, executed, send };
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

describe('FxTicket: errores de validación accesibles', () => {
    it('un importe no numérico marca el importe y le da el foco', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: 'abc' } });
        await ui.send();
        expectOnly(ui.amount, [ui.rate, ui.executed]);
        expect(ui.submitFx).not.toHaveBeenCalled();
    });

    it('un importe cero o negativo marca el importe', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: '0' } });
        await ui.send();
        expectOnly(ui.amount, [ui.rate, ui.executed]);
    });

    it('un tipo no numérico marca el tipo, no el importe', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: 'xx' } });
        await ui.send();
        expectOnly(ui.rate, [ui.amount, ui.executed]);
    });

    it('un tipo cero o negativo marca el tipo', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '-1' } });
        await ui.send();
        expectOnly(ui.rate, [ui.amount, ui.executed]);
    });

    it('sin fecha marca la fecha', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '1,1' } });
        fireEvent.change(ui.executed, { target: { value: '' } });
        await ui.send();
        expectOnly(ui.executed, [ui.amount, ui.rate]);
    });

    it('una fecha futura marca la fecha', async () => {
        const ui = setup();
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '1,1' } });
        fireEvent.change(ui.executed, { target: { value: '2999-01-01T10:00' } });
        await ui.send();
        expectOnly(ui.executed, [ui.amount, ui.rate]);
        expect(ui.submitFx).not.toHaveBeenCalled();
    });

    it('al editar un campo el error y el enlace desaparecen', async () => {
        const ui = setup();
        await ui.send();
        fireEvent.change(ui.amount, { target: { value: '1' } });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(ui.amount).not.toHaveAttribute('aria-invalid', 'true');
        expect(ui.amount).not.toHaveAttribute('aria-describedby');
    });
});

describe('FxTicket: duplicado de un rechazo', () => {
    it('muestra el motivo del rechazo previo en el aviso de duplicado', async () => {
        const ui = setup();
        ui.submitFx.mockResolvedValue({ ok: true, outcome: 'duplicate', reason: 'Sin saldo suficiente en EUR: necesitas 100,00 y hay 50,00.', state: {} as never });
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '1.1' } });
        fireEvent.change(ui.executed, { target: { value: '2026-06-15T12:00' } });
        await ui.send();
        const aviso = screen.getByText(/Ya consta como rechazada con ese identificador/);
        // El motivo del rechazo previo debe verse, no solo el prefijo del aviso.
        expect(aviso.textContent).toContain('necesitas 100,00');
    });
});

describe('FxTicket: duplicado de un fill', () => {
    it('sin motivo muestra el aviso de ya registrada, sin error', async () => {
        const ui = setup();
        ui.submitFx.mockResolvedValue({ ok: true, outcome: 'duplicate', reason: null, state: {} as never });
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '1.1' } });
        fireEvent.change(ui.executed, { target: { value: '2026-06-15T12:00' } });
        await ui.send();
        expect(screen.getByText(/Ya estaba registrada \(mismo identificador\): no se duplicó/)).toBeTruthy();
    });
});

describe('FxTicket: rechazo sin motivo', () => {
    it('muestra el motivo genérico cuando el servidor no da razón', async () => {
        const ui = setup();
        ui.submitFx.mockResolvedValue({ ok: true, outcome: 'rejected', reason: null, state: {} as never });
        fireEvent.change(ui.amount, { target: { value: '100' } });
        fireEvent.change(ui.rate, { target: { value: '1.1' } });
        fireEvent.change(ui.executed, { target: { value: '2026-06-15T12:00' } });
        await ui.send();
        expect(screen.getByText('Conversión rechazada: motivo no indicado.')).toBeTruthy();
    });
});

describe('FxTicket: saldo real de la cuenta', () => {
    it('con cuenta muestra el saldo de la divisa origen, formateado con su divisa', () => {
        const submitFx = vi.fn<SubmitFx>();
        const account = { cashEUR: 1234.5, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [], violations: [], notices: [] };
        render(<FxTicket submitFx={submitFx} account={account as never} />);
        // Formato es-ES con la divisa EUR, no un número crudo.
        expect(screen.getByText(/Saldo disponible:/).textContent).toMatch(/Saldo disponible: 1\.234,50\s€/);
    });
    it('al cambiar el origen a USD el saldo mostrado es el de USD, no el de EUR', () => {
        const submitFx = vi.fn<SubmitFx>();
        const account = { cashEUR: 1234.5, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [], violations: [], notices: [] };
        render(<FxTicket submitFx={submitFx} account={account as never} />);
        fireEvent.click(screen.getByRole('button', { name: 'USD' }));
        const saldo = screen.getByText(/Saldo disponible:/).textContent;
        expect(saldo).toMatch(/Saldo disponible: 500,00\sUS\$/);
        expect(saldo).not.toContain('1.234,50');
    });
});
