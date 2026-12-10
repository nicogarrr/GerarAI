import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { SplitTicket } from '@/components/paper-trading/SplitTicket';
import type { DemoStateView, SubmitResult, SubmitSplit } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
const state = {} as DemoStateView;
const ok = (outcome: 'filled' | 'rejected' | 'duplicate', reason: string | null = null): SubmitResult => ({ ok: true, outcome, reason, state });
const setup = (submit: ReturnType<typeof vi.fn>, locale: 'es' | 'en' = 'en') => {
    render(
        <LocaleProvider locale={locale}>
            <SplitTicket submitSplit={submit as unknown as SubmitSplit} />
        </LocaleProvider>,
    );
    const field = (re: RegExp) => screen.getByLabelText(re);
    return { field, send: async () => { await act(async () => { fireEvent.submit(screen.getByRole('form')); }); } };
};

describe('SplitTicket', () => {
    it('envía símbolo en mayúsculas, razón y fecha; muestra el aviso al ejecutarse', async () => {
        const submit = vi.fn().mockResolvedValue(ok('filled'));
        const ui = setup(submit);
        fireEvent.change(ui.field(/Symbol/), { target: { value: 'san' } });
        await ui.send();
        expect(submit).toHaveBeenCalledOnce();
        expect(submit.mock.calls[0][0]).toMatchObject({ symbol: 'SAN', ratioNew: 2, ratioOld: 1 });
        expect(screen.getByText('Split recorded.')).toBeTruthy();
    });
    it('razón 1:1 o símbolo vacío no llegan al servidor', async () => {
        const submit = vi.fn();
        const ui = setup(submit);
        await ui.send();
        expect(screen.getByText('Enter the symbol.')).toBeTruthy();
        fireEvent.change(ui.field(/Symbol/), { target: { value: 'SAN' } });
        fireEvent.change(ui.field(/^New shares/), { target: { value: '1' } });
        await ui.send();
        expect(screen.getByText('A 1:1 split changes nothing.')).toBeTruthy();
        expect(submit).not.toHaveBeenCalled();
    });
    it('un rechazo muestra el motivo traducido y un fallo de red conserva el id', async () => {
        const submit = vi.fn()
            .mockResolvedValueOnce(ok('rejected', 'No hay posición abierta en SAN: no hay nada que ajustar por el split.'))
            .mockResolvedValueOnce({ ok: false, error: 'boom' })
            .mockResolvedValueOnce(ok('filled'));
        const ui = setup(submit);
        fireEvent.change(ui.field(/Symbol/), { target: { value: 'SAN' } });
        await ui.send();
        expect(screen.getByText(/Nothing to adjust for the split: SAN is not held/)).toBeTruthy();
        await ui.send();
        await ui.send();
        const ids = submit.mock.calls.map((c) => c[0].clientOrderId);
        expect(ids[2]).toBe(ids[1]);
        expect(ids[1]).not.toBe(ids[0]);
    });
    it('duplicado informa sin error', async () => {
        const submit = vi.fn().mockResolvedValue(ok('duplicate'));
        const ui = setup(submit, 'es');
        fireEvent.change(ui.field(/Símbolo/), { target: { value: 'SAN' } });
        await ui.send();
        expect(screen.getByText('Este split ya estaba registrado.')).toBeTruthy();
    });
});

describe('SplitTicket - duplicado de rechazo', () => {
    it('muestra el motivo del rechazo previo y pide corregir', async () => {
        const submit = vi.fn().mockResolvedValue(ok('duplicate', 'No hay posición abierta en SAN: no hay nada que ajustar por el split.'));
        const ui = setup(submit, 'es');
        fireEvent.change(ui.field(/Símbolo/), { target: { value: 'SAN' } });
        await ui.send();
        expect(screen.getByText(/Este split ya se había rechazado: No hay posición abierta en SAN/)).toBeTruthy();
    });
});

describe('SplitTicket - rechazo sin motivo', () => {
    it('muestra la razón genérica cuando el servidor no da motivo', async () => {
        const submit = vi.fn().mockResolvedValue(ok('rejected'));
        const ui = setup(submit);
        fireEvent.change(ui.field(/Symbol/), { target: { value: 'SAN' } });
        await ui.send();
        expect(screen.getByText('Split rejected: reason not given')).toBeTruthy();
    });
});
