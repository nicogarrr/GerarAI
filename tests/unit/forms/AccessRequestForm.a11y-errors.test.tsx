import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { requestAccess } = vi.hoisted(() => ({ requestAccess: vi.fn() }));
vi.mock('@/lib/actions/access-request.actions', () => ({ requestAccess }));

import AccessRequestForm from '@/components/forms/AccessRequestForm';
import { LocaleProvider } from '@/lib/i18n/client';

function submit({ withOutsideLink = false, focusEmail = false }: { withOutsideLink?: boolean; focusEmail?: boolean } = {}) {
    render(
        <LocaleProvider locale="es">
            <AccessRequestForm />
            {withOutsideLink ? <a href="/metodologia">Ver metodología</a> : null}
        </LocaleProvider>,
    );
    fireEvent.change(screen.getByLabelText('Nombre'), { target: { value: 'Nico' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'nico@example' } });
    fireEvent.click(screen.getByLabelText(/Términos de uso/));
    if (focusEmail) screen.getByLabelText('Email').focus();
    fireEvent.submit(screen.getByRole('form', { name: 'Pedir acceso a GerarAI' }));
}

describe('AccessRequestForm: errores de campo accesibles', () => {
    beforeEach(() => requestAccess.mockReset());

    it('un error del email marca el campo, lo enlaza al aviso y le da el foco', async () => {
        requestAccess.mockResolvedValue({ ok: false, field: 'email', message: 'Email no válido' });
        submit();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Email no válido');
        const email = screen.getByLabelText('Email');
        expect(email).toHaveAttribute('aria-invalid', 'true');
        expect(email.getAttribute('aria-describedby')).toBe(alert.id);
        await waitFor(() => expect(email).toHaveFocus());
        expect(screen.getByLabelText('Nombre')).not.toHaveAttribute('aria-describedby');
    });

    it('un error del nombre apunta al nombre, no al email', async () => {
        requestAccess.mockResolvedValue({ ok: false, field: 'name', message: 'Falta el nombre' });
        submit();
        const alert = await screen.findByRole('alert');
        const name = screen.getByLabelText('Nombre');
        expect(name.getAttribute('aria-describedby')).toBe(alert.id);
        await waitFor(() => expect(name).toHaveFocus());
        expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-describedby');
    });

    it('un error de la nota marca la nota y le da el foco', async () => {
        requestAccess.mockResolvedValue({ ok: false, field: 'note', message: 'Nota demasiado larga' });
        submit();
        const alert = await screen.findByRole('alert');
        const note = screen.getByLabelText(/Nota/);
        expect(note).toHaveAttribute('aria-invalid', 'true');
        expect(note.getAttribute('aria-describedby')).toBe(alert.id);
        await waitFor(() => expect(note).toHaveFocus());
        expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid', 'true');
    });

    it('un error sin campo (red) es alerta y no roba el foco', async () => {
        requestAccess.mockRejectedValueOnce(new Error('x'));
        submit();
        await screen.findByRole('alert');
        for (const label of ['Nombre', 'Email']) {
            expect(screen.getByLabelText(label)).not.toHaveFocus();
            expect(screen.getByLabelText(label)).not.toHaveAttribute('aria-describedby');
        }
    });

    it('un reintento correcto sustituye la alerta por el estado de éxito', async () => {
        requestAccess.mockResolvedValueOnce({ ok: false, field: 'email', message: 'Email no válido' });
        submit();
        await screen.findByRole('alert');
        requestAccess.mockResolvedValueOnce({ ok: true, message: 'Solicitud recibida.' });
        fireEvent.submit(screen.getByRole('form', { name: 'Pedir acceso a GerarAI' }));
        expect(await screen.findByRole('status')).toHaveTextContent('Solicitud recibida.');
    });
});


describe('AccessRequestForm: foco al confirmar la solicitud', () => {
    beforeEach(() => requestAccess.mockReset());

    it('tras desaparecer el campo enfocado, enfoca el estado de éxito', async () => {
        requestAccess.mockResolvedValueOnce({ ok: true, message: 'Solicitud recibida.' });
        submit({ focusEmail: true });
        const status = await screen.findByRole('status');
        expect(status).toHaveTextContent('Solicitud recibida.');
        await waitFor(() => expect(status).toHaveFocus());
        expect(status).toHaveAttribute('tabindex', '-1');
    });

    it('no roba el foco si la persona salió del formulario mientras esperaba', async () => {
        let resolve!: (result: { ok: true; message: string }) => void;
        requestAccess.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
        submit({ withOutsideLink: true, focusEmail: true });
        const elsewhere = screen.getByRole('link', { name: 'Ver metodología' });
        elsewhere.focus();
        resolve({ ok: true, message: 'Solicitud recibida.' });
        expect(await screen.findByRole('status')).toBeInTheDocument();
        expect(elsewhere).toHaveFocus();
    });
});
