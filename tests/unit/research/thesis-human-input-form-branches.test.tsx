import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';

const submit = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/research.actions', () => ({ submitThesisHumanInput: submit }));

import ThesisHumanInputForm from '@/components/research/ThesisHumanInputForm';

beforeEach(() => { submit.mockReset(); });

function fill(value: string, locale: Locale = 'es') {
    render(<LocaleProvider locale={locale}><ThesisHumanInputForm ticker="NVDA" /></LocaleProvider>);
    const form = document.querySelector('form')!;
    const set = (name: string, v: string) => fireEvent.change(form.querySelector(`[name="${name}"]`)!, { target: { value: v } });
    set('driver_key', 'revenue'); set('fiscal_year', '2027'); set('value', value); set('source', 'Q4'); set('rationale', 'why');
    return form;
}

describe('ThesisHumanInputForm: validación y errores', () => {
    it('es-ES: «1.234,56» se envía canónico y se confirma', async () => {
        submit.mockResolvedValue(undefined);
        const form = fill('1.234,56');
        fireEvent.submit(form);
        await waitFor(() => expect(submit).toHaveBeenCalledOnce());
        expect(submit.mock.calls[0][0]).toBe('NVDA');
        const data = submit.mock.calls[0][1] as FormData;
        expect(data.get('value')).toBe('1234.56');
        expect(data.get('scenario')).toBe('base');
        expect(await screen.findByRole('status')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('en inglés «1,234» es válido (miles) y se envía como 1234', async () => {
        submit.mockResolvedValue(undefined);
        fireEvent.submit(fill('1,234', 'en'));
        await waitFor(() => expect(submit).toHaveBeenCalledOnce());
        expect((submit.mock.calls[0][1] as FormData).get('value')).toBe('1234');
    });

    it('en castellano «1,234» es ambiguo: se rechaza sin llamar a la acción', async () => {
        fireEvent.submit(fill('1,234', 'es'));
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(submit).not.toHaveBeenCalled();
        expect(screen.getByRole('button')).not.toBeDisabled();
    });

    it('ambiguo e inválido enseñan mensajes distintos', async () => {
        const first = render(<LocaleProvider locale="es"><ThesisHumanInputForm ticker="A" /></LocaleProvider>);
        const msgFor = async (value: string) => {
            const form = first.container.querySelector('form')!;
            fireEvent.change(form.querySelector('[name="value"]')!, { target: { value } });
            fireEvent.submit(form);
            await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
            return screen.getByRole('alert').textContent;
        };
        const ambiguous = await msgFor('1,234');
        const invalid = await msgFor('abc');
        expect(ambiguous).toBeTruthy();
        expect(invalid).toBeTruthy();
        expect(ambiguous).not.toBe(invalid);
        expect(submit).not.toHaveBeenCalled();
    });

    it('valor vacío cuenta como inválido', async () => {
        const form = fill('');
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(submit).not.toHaveBeenCalled();
    });

    it('si la acción falla con Error se muestra su mensaje y no hay confirmación', async () => {
        submit.mockImplementation(() => Promise.reject(new Error('Backend caído')));
        const form = fill('10,5');
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toHaveTextContent('Backend caído');
        expect(screen.queryByRole('status')).toBeNull();
    });

    it('si falla con algo que no es Error se muestra el texto genérico', async () => {
        submit.mockImplementation(() => Promise.reject('raro'));
        const form = fill('10,5');
        fireEvent.submit(form);
        const alert = await screen.findByRole('alert');
        expect(alert.textContent).not.toBe('raro');
        expect(alert.textContent?.length).toBeGreaterThan(5);
    });

    it('mientras envía el botón queda desactivado y un segundo submit no duplica', async () => {
        let resolve!: () => void;
        submit.mockReturnValue(new Promise<void>((r) => { resolve = r; }));
        const form = fill('7');
        fireEvent.submit(form);
        await waitFor(() => expect(screen.getByRole('button', { name: /guardando|saving/i })).toBeDisabled());
        fireEvent.submit(form);
        expect(submit).toHaveBeenCalledOnce();
        resolve();
        await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
        expect(screen.getByRole('button', { name: /guardar|save/i })).not.toBeDisabled();
    });

    it('un fallo previo se limpia al reintentar con éxito', async () => {
        submit.mockImplementationOnce(() => Promise.reject(new Error('primer fallo'))).mockResolvedValueOnce(undefined);
        const form = fill('3');
        fireEvent.submit(form);
        await screen.findByRole('alert');
        fireEvent.submit(form);
        await screen.findByRole('status');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('un nuevo intento limpia el mensaje y el error anteriores', async () => {
        submit.mockResolvedValueOnce(undefined).mockImplementationOnce(() => Promise.reject(new Error('segundo fallo')));
        const form = fill('3');
        fireEvent.submit(form);
        await screen.findByRole('status');
        fireEvent.submit(form);
        await screen.findByRole('alert');
        expect(screen.queryByRole('status')).toBeNull();
    });
});
