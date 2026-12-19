import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { callAuthEndpoint, isPasswordResetEmailConfigured, requireAuthenticatedUser, getCredentialState, setPasswordApi, getLocale } = vi.hoisted(() => ({
    callAuthEndpoint: vi.fn(),
    isPasswordResetEmailConfigured: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    getCredentialState: vi.fn(),
    setPasswordApi: vi.fn(),
    getLocale: vi.fn(),
}));
vi.mock('@/lib/auth/endpoint', () => ({ callAuthEndpoint }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/auth/credential-account', () => ({ getCredentialState }));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: async () => ({ api: { setPassword: setPasswordApi } }) }));
vi.mock('@/lib/i18n/server', () => ({ getLocale }));
vi.mock('next/headers', () => ({ headers: async () => new Headers() }));

import { AppError } from '@/lib/types/errors';
import { requestPasswordReset, resetPasswordWithToken, changePassword, setPassword } from '@/lib/actions/password.actions';

const ENV_KEYS = ['NEXT_PUBLIC_SITE_URL', 'BETTER_AUTH_URL', 'VERCEL_URL'] as const;

beforeEach(() => {
    vi.clearAllMocks();
    getLocale.mockResolvedValue('es');
    vi.spyOn(console, 'error').mockImplementation(() => {});
    isPasswordResetEmailConfigured.mockReturnValue(true);
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
    getCredentialState.mockResolvedValue({ hasPassword: true, providers: ['credential'], sessionFresh: true });
    setPasswordApi.mockResolvedValue({});
    for (const key of ENV_KEYS) delete process.env[key];
});

afterEach(() => {
    for (const key of ENV_KEYS) delete process.env[key];
});

describe('requestPasswordReset', () => {
    it('sin SMTP configurado: no llama al endpoint y lo dice claro', async () => {
        isPasswordResetEmailConfigured.mockReturnValue(false);
        const result = await requestPasswordReset('nico@example.com');
        expect(result.kind).toBe('error');
        expect(result.emailConfigured).toBe(false);
        expect(result.message).toContain('no podemos enviar enlaces de restablecimiento');
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('email inválido: valida antes de llamar al endpoint', async () => {
        for (const bad of ['sin-arroba', 'a@b', '@example.com', 'a b@example.com']) {
            const result = await requestPasswordReset(bad);
            expect(result).toEqual({ kind: 'error', emailConfigured: true, message: 'Introduce un email válido.' });
        }
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('normaliza el email (trim + minúsculas) y construye el redirectTo sin barra duplicada', async () => {
        process.env.NEXT_PUBLIC_SITE_URL = 'https://gerarai.example/';
        callAuthEndpoint.mockResolvedValue({});
        const result = await requestPasswordReset('  NICO@Example.COM  ');
        expect(callAuthEndpoint).toHaveBeenCalledWith('/request-password-reset', {
            email: 'nico@example.com',
            redirectTo: 'https://gerarai.example/reset-password',
        });
        expect(result.kind).toBe('neutral');
        expect(result.emailConfigured).toBe(true);
    });

    it.each([
        ['es', 'Si tienes una cuenta, comprueba si ha llegado un enlace de restablecimiento, también en spam. Si no llega, espera unos minutos antes de volver a intentarlo.'],
        ['en', 'If you have an account, check for a password reset link, including in your spam folder. If it doesn’t arrive, wait a few minutes before trying again.'],
    ] as const)('los fallos de origen indeterminado no confirman el envío ni distinguen cuentas (%s)', async (locale, message) => {
        getLocale.mockResolvedValue(locale);
        callAuthEndpoint.mockResolvedValueOnce({});
        const accepted = await requestPasswordReset('fixture@example.invalid');
        expect(accepted).toEqual({ kind: 'neutral', emailConfigured: true, message });
        for (const code of ['AUTH_ENDPOINT_ERROR', 'AUTH_UNAVAILABLE']) {
            for (const status of [429, 503]) {
                callAuthEndpoint.mockRejectedValueOnce(new AppError('fixture internal detail', code, status));
                expect(await requestPasswordReset('fixture@example.invalid')).toEqual(accepted);
            }
        }
        expect(callAuthEndpoint).toHaveBeenCalledTimes(5);
    });

    it.each([
        ['es', 'No se pudo procesar la solicitud. Inténtalo de nuevo en unos minutos.'],
        ['en', 'The request could not be processed. Please try again in a few minutes.'],
    ] as const)('informa de un fallo seguro antes del handler (%s)', async (locale, message) => {
        getLocale.mockResolvedValue(locale);
        callAuthEndpoint.mockRejectedValueOnce(new AppError('fixture internal detail', 'AUTH_PRE_HANDLER_UNAVAILABLE', 503));
        expect(await requestPasswordReset('fixture@example.invalid')).toEqual({ kind: 'error', emailConfigured: true, message });
        expect(callAuthEndpoint).toHaveBeenCalledTimes(1);
    });
});

describe('resetPasswordWithToken', () => {
    const base = { token: 'tok123', newPassword: 'nueva-secreta', confirmPassword: 'nueva-secreta' };

    it('token vacío -> enlace caducado, sin llamar al endpoint', async () => {
        const result = await resetPasswordWithToken({ ...base, token: '   ' });
        expect(result.success).toBe(false);
        expect(result.message).toContain('caducado');
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('contraseña fuera de rango (7 y 129) -> error de longitud', async () => {
        expect((await resetPasswordWithToken({ ...base, newPassword: '1234567', confirmPassword: '1234567' })).message)
            .toBe('La contraseña debe tener entre 8 y 128 caracteres.');
        const larga = 'a'.repeat(129);
        expect((await resetPasswordWithToken({ ...base, newPassword: larga, confirmPassword: larga })).message)
            .toBe('La contraseña debe tener entre 8 y 128 caracteres.');
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('contraseñas distintas -> no coinciden', async () => {
        const result = await resetPasswordWithToken({ ...base, confirmPassword: 'otra-distinta' });
        expect(result).toEqual({ success: false, message: 'Las contraseñas no coinciden.' });
    });

    it('OK: envía el token recortado y confirma el cambio', async () => {
        callAuthEndpoint.mockResolvedValue({});
        const result = await resetPasswordWithToken({ ...base, token: '  tok123  ' });
        expect(callAuthEndpoint).toHaveBeenCalledWith('/reset-password', { newPassword: 'nueva-secreta', token: 'tok123' });
        expect(result).toEqual({ success: true, message: 'Contraseña actualizada. Inicia sesión con la nueva contraseña.' });
    });

    it.each([
        [429, 'Demasiados intentos. Espera un momento antes de volver a intentarlo.'],
        [500, 'No se pudo guardar la contraseña. Inténtalo de nuevo.'],
        [503, 'No se pudo guardar la contraseña. Inténtalo de nuevo.'],
    ])('HTTP %s no trata el enlace como caducado ni vuelve a enviar el cambio', async (status, message) => {
        callAuthEndpoint.mockRejectedValueOnce(new AppError('fixture internal detail', 'AUTH_ENDPOINT_ERROR', status));
        const result = await resetPasswordWithToken(base);
        expect(result).toEqual({ success: false, message });
        expect(callAuthEndpoint).toHaveBeenCalledTimes(1);
    });

    it('endpoint rechaza -> enlace caducado sin filtrar el motivo real', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('TOKEN_EXPIRED detail', 'AUTH_ENDPOINT_ERROR', 400));
        const result = await resetPasswordWithToken(base);
        expect(result).toEqual({ success: false, message: 'El enlace no es válido o ha caducado. Pide uno nuevo.' });
    });
});

describe('changePassword', () => {
    const base = { currentPassword: 'actual-secreta', newPassword: 'nueva-secreta', confirmPassword: 'nueva-secreta' };

    it('exige usuario autenticado antes de validar nada', async () => {
        requireAuthenticatedUser.mockRejectedValue(new AppError('No autenticado', 'AUTH_ERROR', 401));
        await expect(changePassword(base)).rejects.toThrow('No autenticado');
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('sin contraseña actual -> error sin llamar al endpoint', async () => {
        expect(await changePassword({ ...base, currentPassword: '' })).toEqual({ success: false, message: 'Introduce tu contraseña actual.' });
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('nueva igual a la actual -> error específico', async () => {
        expect(await changePassword({ ...base, newPassword: base.currentPassword, confirmPassword: base.currentPassword }))
            .toEqual({ success: false, message: 'La contraseña nueva debe ser distinta de la actual.' });
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('OK: revoca las demás sesiones y mantiene la actual', async () => {
        callAuthEndpoint.mockResolvedValue({});
        const result = await changePassword(base);
        expect(callAuthEndpoint).toHaveBeenCalledWith('/change-password', {
            currentPassword: 'actual-secreta',
            newPassword: 'nueva-secreta',
            revokeOtherSessions: true,
        });
        expect(result).toEqual({ success: true, message: 'Contraseña cambiada. Las demás sesiones se han cerrado.' });
    });

    it('429 -> demasiados intentos; 400/401 -> revisa la actual; otro -> genérico', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('rate', 'AUTH_ENDPOINT_ERROR', 429));
        expect((await changePassword(base)).message).toBe('Demasiados intentos. Espera un momento antes de volver a intentarlo.');
        callAuthEndpoint.mockRejectedValue(new AppError('bad', 'AUTH_ENDPOINT_ERROR', 401));
        expect((await changePassword(base)).message).toBe('No se pudo cambiar la contraseña. Revisa que la actual sea correcta.');
        callAuthEndpoint.mockRejectedValue(new AppError('boom', 'AUTH_ENDPOINT_ERROR', 500));
        expect((await changePassword(base)).message).toBe('No se pudo cambiar la contraseña. Inténtalo de nuevo.');
    });
});


describe('setPassword (PAS-01, cuenta OAuth-only)', () => {
    const base = { newPassword: 'nueva-secreta', confirmPassword: 'nueva-secreta' };

    it('OAuth-only con sesión fresca: crea la contraseña vía setPassword server-side', async () => {
        getCredentialState.mockResolvedValue({ hasPassword: false, providers: ['google'], sessionFresh: true });
        const result = await setPassword(base);
        expect(result.success).toBe(true);
        expect(setPasswordApi).toHaveBeenCalledWith({ body: { newPassword: 'nueva-secreta' }, headers: expect.any(Headers) });
    });

    it('OAuth-only con sesión vieja: exige reautenticarse con el proveedor y no crea nada', async () => {
        getCredentialState.mockResolvedValue({ hasPassword: false, providers: ['github'], sessionFresh: false });
        const result = await setPassword(base);
        expect(result.success).toBe(false);
        expect(result.message).toContain('vuelve a entrar con tu proveedor');
        expect(setPasswordApi).not.toHaveBeenCalled();
    });

    it('con contraseña ya creada: manda al cambio con la actual', async () => {
        const result = await setPassword(base);
        expect(result.success).toBe(false);
        expect(result.message).toContain('ya tiene contraseña');
        expect(setPasswordApi).not.toHaveBeenCalled();
    });

    it('changePassword en OAuth-only guía a crearla primero', async () => {
        getCredentialState.mockResolvedValue({ hasPassword: false, providers: ['google'], sessionFresh: true });
        const result = await changePassword({ currentPassword: 'x', newPassword: 'nueva-secreta', confirmPassword: 'nueva-secreta' });
        expect(result.success).toBe(false);
        expect(result.message).toContain('créala primero');
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });
});
