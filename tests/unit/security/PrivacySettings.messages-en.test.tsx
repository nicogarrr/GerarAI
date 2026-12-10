import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';

const { del, exp, toastError, toastSuccess, push } = vi.hoisted(() => ({ del: vi.fn(), exp: vi.fn(), toastError: vi.fn(), toastSuccess: vi.fn(), push: vi.fn() }));
vi.mock('@/lib/actions/privacy.actions', () => ({ deleteAccount: del, exportAccountData: exp }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { error: toastError, success: toastSuccess } }));

import PrivacySettings from '@/components/security/PrivacySettings';

beforeEach(() => { del.mockReset(); exp.mockReset(); toastError.mockReset(); toastSuccess.mockReset(); push.mockReset(); });

function submitDelete(locale: 'es' | 'en') {
    const { container } = render(<LocaleProvider locale={locale}><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.change(container.querySelector('#delete-confirmation')!, { target: { value: 'a@b.c' } });
    fireEvent.change(container.querySelector('#delete-password')!, { target: { value: 'secret' } });
    fireEvent.click(container.querySelector('#delete-understood')!);
    fireEvent.submit(container.querySelector('form')!);
}

it.each([
    ['Contraseña incorrecta. No se ha borrado nada.', 'Wrong password. Nothing has been deleted.'],
    ['Demasiados intentos. Espera un momento antes de volver a intentarlo.', 'Too many attempts. Wait a moment before retrying.'],
    ['No se pudo borrar la cuenta. No se ha eliminado nada. Inténtalo de nuevo.', 'The account could not be deleted. Nothing has been removed. Please retry.'],
    ['Tus datos de investigación se han borrado, pero la cuenta de acceso sigue activa. Vuelve a intentarlo para cerrarla definitivamente.', 'Your research data has been deleted, but your sign-in account is still active. Retry to close it for good.'],
])('in English a failed deletion explains «%s» in English', async (spanish, english) => {
    del.mockResolvedValue({ success: false, message: spanish });
    submitDelete('en');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(english);
    expect(toastError).not.toHaveBeenCalled();
});

it('in English the deletion confirmation reads in English', async () => {
    del.mockResolvedValue({ success: true, message: 'Cuenta y datos eliminados. Se han cerrado todas las sesiones.' });
    submitDelete('en');
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(toastSuccess.mock.calls[0][1]).toEqual({ description: 'Account and data deleted. All sessions have been signed out.' });
});

it('in Spanish the message is shown as is', async () => {
    del.mockResolvedValue({ success: false, message: 'Contraseña incorrecta. No se ha borrado nada.' });
    submitDelete('es');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Contraseña incorrecta. No se ha borrado nada.');
    expect(alert).toHaveFocus();
});

it('in English a failed export explains the error in English', async () => {
    exp.mockRejectedValue(new Error('El servicio de datos no responde. Inténtalo de nuevo en unos minutos.'));
    render(<LocaleProvider locale="en"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.click(screen.getAllByRole('button')[0]);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The data service is not responding. Please retry in a few minutes.');
    expect(toastError).not.toHaveBeenCalled();
});

it('the alert is cleared when the user retries and succeeds', async () => {
    exp.mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce({ content: 'a', contentType: 'text/plain', filename: 'a.txt' });
    render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.click(screen.getAllByRole('button')[0]);
    await screen.findByRole('alert');
    fireEvent.click(screen.getAllByRole('button')[0]);
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
});

it('a thrown deletion shows the session alert and focuses it', async () => {
    del.mockRejectedValueOnce(new Error('boom'));
    submitDelete('es');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveFocus();
});

it('the deletion alert is cleared when the user resubmits', async () => {
    del.mockResolvedValueOnce({ success: false, message: 'Contraseña incorrecta. No se ha borrado nada.' })
        .mockResolvedValueOnce({ success: true, message: 'ok' });
    const { container } = render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.change(container.querySelector('#delete-confirmation')!, { target: { value: 'a@b.c' } });
    fireEvent.change(container.querySelector('#delete-password')!, { target: { value: 'secret' } });
    fireEvent.click(container.querySelector('#delete-understood')!);
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByRole('alert');
    fireEvent.submit(container.querySelector('form')!);
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
});

it('a successful export shows the success toast and no alert', async () => {
    exp.mockResolvedValueOnce({ content: 'a', contentType: 'text/plain', filename: 'a.txt' });
    render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.click(screen.getAllByRole('button')[0]);
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('alert')).toBeNull();
});

it('a non-Error export rejection shows a retry message', async () => {
    exp.mockRejectedValueOnce('boom');
    render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.click(screen.getAllByRole('button')[0]);
    const alert = await screen.findByRole('alert');
    expect(alert.querySelectorAll('p')[1].textContent!.length).toBeGreaterThan(5);
});

it('a thrown deletion explains the session is unavailable', async () => {
    del.mockRejectedValueOnce(new Error('boom'));
    submitDelete('es');
    const alert = await screen.findByRole('alert');
    expect(alert.querySelectorAll('p')[1].textContent!.length).toBeGreaterThan(5);
    expect(alert).not.toHaveTextContent('boom');
});

it('two failed deletions in a row leave exactly one alert, focused', async () => {
    del.mockResolvedValue({ success: false, message: 'Contraseña incorrecta. No se ha borrado nada.' });
    const { container } = render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.change(container.querySelector('#delete-confirmation')!, { target: { value: 'a@b.c' } });
    fireEvent.change(container.querySelector('#delete-password')!, { target: { value: 'secret' } });
    fireEvent.click(container.querySelector('#delete-understood')!);
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByRole('alert');
    fireEvent.submit(container.querySelector('form')!);
    await waitFor(() => expect(del).toHaveBeenCalledTimes(2));
    expect(await screen.findAllByRole('alert')).toHaveLength(1);
    expect(screen.getByRole('alert')).toHaveFocus();
});

it('a successful deletion redirects to /sign-in', async () => {
    del.mockResolvedValueOnce({ success: true, message: 'ok' });
    submitDelete('es');
    await waitFor(() => expect(push).toHaveBeenCalledWith('/sign-in'));
});

it('submitting without the checkbox warns and does not delete', async () => {
    const { container } = render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    fireEvent.change(container.querySelector('#delete-confirmation')!, { target: { value: 'a@b.c' } });
    fireEvent.change(container.querySelector('#delete-password')!, { target: { value: 'secret' } });
    fireEvent.submit(container.querySelector('form')!);
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(del).not.toHaveBeenCalled();
});

// /security monta varios forms a la vez (3-dic-2026, prod 375px): el de 2FA,
// el de cambio de contraseña y el de borrado/exportación convivían sin nombre
// accesible y un lector de pantalla los anunciaba como «formulario»
// indistinguibles (mismo arreglo que #6618 en /settings).

it('el formulario de borrado se anuncia con su nombre en es y en', () => {
    const { unmount } = render(<LocaleProvider locale="es"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    expect(screen.getByRole('form', { name: 'Borrar mi cuenta' })).toBeInTheDocument();
    unmount();
    render(<LocaleProvider locale="en"><PrivacySettings email="a@b.c" /></LocaleProvider>);
    expect(screen.getByRole('form', { name: 'Delete my account' })).toBeInTheDocument();
});
