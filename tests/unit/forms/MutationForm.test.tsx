import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), showError: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: m.error } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));

import { MutationForm } from '@/components/forms/MutationForm';
import { JournalFilingSelect } from '@/components/research/JournalFilingSelect';
import { LocaleProvider } from '@/lib/i18n/client';

function renderForm(action: (formData: FormData) => Promise<unknown>) {
    render(
        <MutationForm action={action} successMessage="Documento ingerido" data-testid="form">
            <input name="titulo" defaultValue="x" />
            <button type="submit">Enviar</button>
        </MutationForm>,
    );
}

beforeEach(() => vi.clearAllMocks());

describe('MutationForm con resultado tipado (carril B)', () => {
    it('un { ok: false } de validacion es error inline, NUNCA exito', async () => {
        // Antes del contrato MutationForm celebraba cualquier resolucion:
        // el rechazo «Elige un documento» salia como «Documento ingerido».
        renderForm(async () => ({ ok: false, cause: 'validation', message: 'Elige un documento para subir.' }));
        fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Elige un documento para subir.'));
        expect(m.success).not.toHaveBeenCalled();
        // La validacion no ofrece reintento: el toast accionable es solo
        // para offline/stale/duplicate.
        expect(m.showError).not.toHaveBeenCalled();
    });

    it('un { ok: true } sigue siendo exito con el successMessage', async () => {
        renderForm(async () => ({ ok: true }));
        fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
        await waitFor(() => expect(m.success).toHaveBeenCalledWith('Documento ingerido'));
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('una accion que resuelve void sigue siendo exito (compatibilidad)', async () => {
        renderForm(async () => undefined);
        fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
        await waitFor(() => expect(m.success).toHaveBeenCalledWith('Documento ingerido'));
    });

    it.each(['result', 'throw'])('can keep a draft on %s failure and reset on success only', async (failureMode) => {
        const action = vi.fn(async (_data: FormData) => ({ ok: true }));
        action.mockImplementationOnce(async () => {
            if (failureMode === 'throw') throw new Error('fetch failed');
            return { ok: false, message: 'No se guardó.' };
        });
        render(
            <MutationForm action={action} preserveInputsOnError resetOnSuccess showSuccessInline successMessage="Guardado">
                <label>Motivo<textarea name="rationale" /></label>
                <label>Documento<select name="filing_alert_id" defaultValue="">
                    <option value="">Sin documento</option><option value="42">Documento de prueba</option>
                </select></label>
                <button name="intent" value="record" type="submit">Guardar</button>
            </MutationForm>,
        );
        const rationale = screen.getByRole('textbox', { name: 'Motivo' });
        const documentSelect = screen.getByRole('combobox', { name: 'Documento' });
        const submit = screen.getByRole('button', { name: 'Guardar' });
        fireEvent.change(rationale, { target: { value: 'Motivo de prueba' } });
        fireEvent.change(documentSelect, { target: { value: '42' } });
        fireEvent.click(submit);
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(rationale).toHaveValue('Motivo de prueba');
        expect(documentSelect).toHaveValue('42');
        expect(m.success).not.toHaveBeenCalled();
        const first = action.mock.calls[0][0];
        expect(Object.fromEntries(first)).toEqual({ rationale: 'Motivo de prueba', filing_alert_id: '42', intent: 'record' });
        fireEvent.click(submit);
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Guardado'));
        expect(Object.fromEntries(action.mock.calls[1][0])).toEqual(Object.fromEntries(first));
        expect(rationale).toHaveValue('');
        expect(documentSelect).toHaveValue('');
    });

    it('ignores a second opted-in submit while the first operation is pending', async () => {
        let finish: (result: { ok: boolean; message?: string }) => void = () => {};
        const pending = new Promise<{ ok: boolean; message?: string }>((resolve) => { finish = resolve; });
        const action = vi.fn(async (_data: FormData) => ({ ok: true })).mockReturnValueOnce(pending);
        render(
            <MutationForm action={action} preserveInputsOnError resetOnSuccess showSuccessInline successMessage="Guardado" aria-label="Diario">
                <label>Motivo<textarea name="rationale" defaultValue="Fixture" /></label>
                <button type="submit">Guardar</button>
            </MutationForm>,
        );
        const form = screen.getByRole('form', { name: 'Diario' });
        const button = screen.getByRole('button', { name: 'Guardar' });
        act(() => {
            fireEvent.submit(form);
            fireEvent.submit(form);
        });
        expect(action).toHaveBeenCalledTimes(1);
        await act(async () => { finish({ ok: false, message: 'Vuelve a intentar.' }); });
        expect(screen.getByRole('alert')).toHaveTextContent('Vuelve a intentar.');
        fireEvent.click(button);
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Guardado'));
        expect(action).toHaveBeenCalledTimes(2);
    });

    it('retries the failed diary submission once without replaying a successful save', async () => {
        const action = vi.fn(async (_data: FormData) => ({ ok: true }))
            .mockRejectedValueOnce(new Error('fetch failed'));
        render(
            <MutationForm action={action} preserveInputsOnError resetOnSuccess successMessage="Guardado">
                <label>Motivo<textarea name="rationale" defaultValue="Mi borrador" /></label>
                <button type="submit">Guardar</button>
            </MutationForm>,
        );
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        await screen.findByRole('alert');
        expect(m.showError.mock.calls[0][1].successMessage).toBeUndefined();
        const retry: () => Promise<void> = m.showError.mock.calls[0][1].onRetry;
        await act(retry);
        await waitFor(() => expect(m.success).toHaveBeenCalledOnce());
        expect(action.mock.calls[1][0].get('rationale')).toBe('Mi borrador');
        await act(retry);
        expect(action).toHaveBeenCalledTimes(2);
    });

    it('does not send a newer diary draft from an obsolete retry notice', async () => {
        const action = vi.fn(async (_data: FormData) => ({ ok: true }))
            .mockRejectedValueOnce(new Error('fetch failed'));
        render(
            <MutationForm action={action} preserveInputsOnError resetOnSuccess successMessage="Guardado">
                <label>Motivo<textarea name="rationale" defaultValue="Anterior" /></label>
                <button type="submit">Guardar</button>
            </MutationForm>,
        );
        const button = screen.getByRole('button', { name: 'Guardar' });
        fireEvent.click(button);
        await screen.findByRole('alert');
        const retry: () => Promise<void> = m.showError.mock.calls[0][1].onRetry;
        fireEvent.change(screen.getByRole('textbox', { name: 'Motivo' }), { target: { value: 'Nuevo' } });
        fireEvent.click(button);
        await waitFor(() => expect(m.success).toHaveBeenCalledOnce());
        expect(action.mock.calls[1][0].get('rationale')).toBe('Nuevo');
        await act(retry);
        expect(action).toHaveBeenCalledTimes(2);
    });

    it.each([['es', 'Motivo'], ['en', 'Documento']] as const)(
        'leaves an edited %s diary draft untouched when a prior retry is clicked', async (locale, editedField) => {
            const action = vi.fn(async (_data: FormData) => ({ ok: true }))
                .mockRejectedValueOnce(new Error('fetch failed'));
            render(
                <LocaleProvider locale={locale}>
                    <MutationForm action={action} preserveInputsOnError resetOnSuccess successMessage="Guardado">
                        <label>Motivo<textarea name="rationale" defaultValue="Anterior" /></label>
                        <JournalFilingSelect label="Documento" noneLabel="Sin fuente" sourceLabel="Fuente" selectClass=""
                            options={[{ id: 1, label: 'Documento 1', url: 'https://example.com/one' },
                                { id: 2, label: 'Documento 2', url: 'https://example.com/two' }]} />
                        <button type="submit" name="intent" value="record">Guardar</button>
                    </MutationForm>
                </LocaleProvider>,
            );
            const button = screen.getByRole('button', { name: 'Guardar' });
            const rationale = screen.getByRole('textbox', { name: 'Motivo' });
            const filing = screen.getByRole('combobox', { name: 'Documento' });
            fireEvent.change(filing, { target: { value: '1' } });
            fireEvent.click(button);
            await screen.findByRole('alert');
            const retry: () => Promise<void> = m.showError.mock.calls[0][1].onRetry;
            if (editedField === 'Motivo') fireEvent.change(rationale, { target: { value: 'Nuevo' } });
            if (editedField === 'Documento') fireEvent.change(filing, { target: { value: '2' } });
            await act(retry);
            expect(action).toHaveBeenCalledOnce();
            expect(rationale).toHaveValue(editedField === 'Motivo' ? 'Nuevo' : 'Anterior');
            expect(filing).toHaveValue(editedField === 'Documento' ? '2' : '1');
            expect(screen.getByRole('link')).toHaveAttribute('href', editedField === 'Documento'
                ? 'https://example.com/two' : 'https://example.com/one');
            expect(screen.getByRole('alert')).toHaveTextContent(locale === 'es'
                ? 'El borrador cambió. Revisa los cambios y vuelve a guardar desde el formulario.'
                : 'The draft changed. Review your changes and save again from the form.');
            fireEvent.click(button);
            await waitFor(() => expect(m.success).toHaveBeenCalledOnce());
            expect(Object.fromEntries(action.mock.calls[1][0])).toEqual({ rationale: editedField === 'Motivo' ? 'Nuevo' : 'Anterior',
                filing_alert_id: editedField === 'Documento' ? '2' : '1', intent: 'record' });
            expect(filing).toHaveValue('');
            expect(screen.queryByRole('link')).not.toBeInTheDocument();
        },
    );

    it('does not retry after leaving the form', async () => {
        const action = vi.fn(async (_data: FormData) => ({ ok: true }))
            .mockRejectedValueOnce(new Error('fetch failed'));
        const { unmount } = render(
            <MutationForm action={action} preserveInputsOnError>
                <input name="rationale" defaultValue="Mi borrador" />
                <button type="submit">Guardar</button>
            </MutationForm>,
        );
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        await screen.findByRole('alert');
        const retry: () => Promise<void> = m.showError.mock.calls[0][1].onRetry;
        unmount();
        await act(retry);
        expect(action).toHaveBeenCalledOnce();
    });

    it('un throw sigue yendo al error inline clasificado', async () => {
        renderForm(async () => { throw new Error('fetch failed'); });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/motor de análisis no responde/i));
        expect(m.success).not.toHaveBeenCalled();
        // offline SI tiene toast accionable con reintento.
        expect(m.showError).toHaveBeenCalledOnce();
    });
});
