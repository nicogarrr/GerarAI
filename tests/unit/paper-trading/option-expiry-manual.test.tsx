import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { OrderTicket } from '@/components/paper-trading/OrderTicket';
import type { DemoStateView, SubmitResult } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: (p: {
    id: string; value: string; ariaLabel: string; onValueChange: (v: string) => void;
    onSelect: (stock: { symbol: string; name: string }) => void;
}) => <><input id={p.id} aria-label={p.ariaLabel} value={p.value} onChange={e => p.onValueChange(e.target.value)} />
    <button type="button" onClick={() => p.onSelect({ symbol: 'MSFT', name: 'Microsoft' })}>Select Microsoft</button></> }));

const state: DemoStateView = { cashEUR: 1000, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [], violations: [], notices: [] };

// Alta manual de opción SIN cadena: el usuario escribe strike y vencimiento a
// mano. El input es type="date", así que el navegador solo entrega '' o una
// fecha civil real yyyy-mm-dd (verificado: '2026-02-30' se sanea a ''). La
// validación de fecha imposible vive en el servidor (validateOptionContract,
// cubierta en options.test.ts); aquí se prueba lo que un usuario puede hacer:
// dejarlo vacío, y elegir la fecha de ejecución respecto al vencimiento.
function setup(submit = vi.fn().mockResolvedValue({ ok: true, outcome: 'filled', reason: null, state } satisfies SubmitResult)) {
    const view = render(<LocaleProvider locale="en"><OrderTicket submitFill={submit} /></LocaleProvider>);
    const form = view.container.querySelector('form')!;
    const field = (suffix: string, value: string) => fireEvent.change(form.querySelector(`[id$="-${suffix}"]`)!, { target: { value } });
    // Deja el ticket listo como opción salvo expiry/executed.
    fireEvent.click(screen.getByRole('button', { name: 'Select Microsoft' }));
    fireEvent.click(screen.getByRole('button', { name: /option/i }));
    field('quantity', '2'); field('price', '12,50'); field('strike', '100');
    const send = async () => { await act(async () => { fireEvent.submit(form); }); };
    return { ...view, form, field, send, submit };
}

beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date('2026-11-15T12:00:00Z')); });
afterEach(() => { vi.useRealTimers(); });

describe('alta manual de opción: vencimiento real, comparado con la ejecución', () => {
    it('sin vencimiento no se envía: aviso de fecha real y foco en el campo', async () => {
        const ui = setup();
        ui.field('executed', '2026-01-01T10:00');
        await ui.send();
        expect(ui.submit).not.toHaveBeenCalled();
        expect(screen.getByRole('alert')).toHaveTextContent(/real yyyy-mm-dd/);
        expect(document.activeElement?.id).toMatch(/-expiry$/);
    });
    it('admite un fill histórico cuyo contrato ya venció HOY si la ejecución fue antes del vencimiento', async () => {
        const ui = setup();
        // Ejecutado en enero, vencía en junio; hoy es noviembre. La regla
        // compara contra la fecha de ejecución, no contra hoy: registrar
        // historia real es el caso de uso del alta manual.
        ui.field('executed', '2026-01-01T10:00'); ui.field('expiry', '2026-06-18');
        await ui.send();
        expect(ui.submit).toHaveBeenCalledWith(expect.objectContaining({
            instrument: { kind: 'opcion', name: 'Microsoft', contract: expect.objectContaining({ underlying: 'MSFT', expiry: '2026-06-18' }) },
        }));
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    it('el día del vencimiento sí se puede ejecutar (cierre en vencimiento)', async () => {
        const ui = setup();
        ui.field('executed', '2026-06-18T10:00'); ui.field('expiry', '2026-06-18');
        await ui.send();
        expect(ui.submit).toHaveBeenCalledWith(expect.objectContaining({
            instrument: expect.objectContaining({ contract: expect.objectContaining({ expiry: '2026-06-18' }) }),
        }));
    });
    it('una ejecución posterior al vencimiento se bloquea con el aviso de contrato vencido', async () => {
        const ui = setup();
        ui.field('executed', '2026-06-19T10:00'); ui.field('expiry', '2026-06-18');
        await ui.send();
        expect(ui.submit).not.toHaveBeenCalled();
        expect(screen.getByRole('alert')).toHaveTextContent(/after the contract expiry/);
        expect(screen.getByRole('alert')).not.toHaveTextContent(/real yyyy-mm-dd/);
    });
});
