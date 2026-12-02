import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getAuth, callAuthEndpoint, authApi } = vi.hoisted(() => ({
    getAuth: vi.fn(),
    callAuthEndpoint: vi.fn(),
    authApi: {
        enableTwoFactor: vi.fn(),
        verifyTOTP: vi.fn(),
        disableTwoFactor: vi.fn(),
        getSession: vi.fn(),
        signOut: vi.fn(),
    },
}));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth }));
vi.mock('@/lib/auth/endpoint', () => ({ callAuthEndpoint }));
vi.mock('next/headers', () => ({
    headers: vi.fn(async () => new Headers()),
    cookies: vi.fn(async () => ({ get: () => undefined })),
}));

import { AppError } from '@/lib/types/errors';
import {
    signUpWithEmail,
    signInWithEmail,
    verifyTwoFactorTotp,
    enableTwoFactorTotp,
    activateTwoFactorTotp,
    disableTwoFactor,
    getTwoFactorStatus,
    signOut,
} from '@/lib/actions/auth.actions';

const signUpInput = {
    email: 'nico@example.com',
    password: 'super-secreta',
    fullName: 'Nico',
    username: 'nico_inversor',
    country: 'ES',
    acceptTerms: true,
} as unknown as SignUpFormData;

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    getAuth.mockResolvedValue({ api: authApi });
});

describe('signUpWithEmail', () => {
    it.each([false, undefined, 'true', 1])('rejects missing or malformed legal acceptance %j before auth or endpoint', async (acceptTerms) => {
        const result = await signUpWithEmail({ ...signUpInput, acceptTerms } as SignUpFormData);
        expect(result).toEqual({ success: false, error: expect.stringMatching(/términos/i) });
        expect(getAuth).not.toHaveBeenCalled();
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });
    it('sin auth disponible -> AUTH_UNAVAILABLE sin llamar al endpoint', async () => {
        getAuth.mockResolvedValue(null);
        const result = await signUpWithEmail(signUpInput);
        expect(result).toEqual({ success: false, error: expect.stringContaining('autenticación no está disponible') });
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('registro OK: el país viaja al endpoint y la respuesta no serializa tokens', async () => {
        callAuthEndpoint.mockResolvedValue({ twoFactorRedirect: false });
        const result = await signUpWithEmail(signUpInput);
        expect(callAuthEndpoint).toHaveBeenCalledWith('/sign-up/email', {
            email: 'nico@example.com',
            password: 'super-secreta',
            name: 'Nico',
            username: 'nico_inversor',
            country: 'ES',
            acceptTerms: true,
        });
        expect(result).toEqual({ success: true });
    });

    it.each(['', 'ab', 'con espacios', 'pepe@correo.com', 'admin'])('username inválido %j: se rechaza antes de llamar a auth o al endpoint', async (username) => {
        const result = await signUpWithEmail({ ...signUpInput, username } as SignUpFormData);
        expect(result.success).toBe(false);
        expect(result.error).toMatch(/usuario/i);
        expect(getAuth).not.toHaveBeenCalled();
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('username normalizado viaja al endpoint (minúsculas, sin espacios)', async () => {
        callAuthEndpoint.mockResolvedValue({ twoFactorRedirect: false });
        await signUpWithEmail({ ...signUpInput, username: '  Nico_Inversor ' } as SignUpFormData);
        expect(callAuthEndpoint).toHaveBeenCalledWith('/sign-up/email', expect.objectContaining({ username: 'nico_inversor' }));
    });

    it('username en uso -> copia propia, sin el texto del upstream', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('Username is already taken. Please try another.', 'AUTH_ENDPOINT_USERNAME_IS_ALREADY_TAKEN', 400));
        const result = await signUpWithEmail(signUpInput);
        expect(result).toEqual({ success: false, error: 'Ese nombre de usuario ya está en uso. Prueba con otro.' });
    });

    it('error AUTH_ENDPOINT_* devuelve la copia segura del endpoint sin reinterpretarla', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('Este email ya está registrado. Inicia sesión.', 'AUTH_ENDPOINT_USER_ALREADY_EXISTS', 422));
        const result = await signUpWithEmail(signUpInput);
        expect(result).toEqual({ success: false, error: 'Este email ya está registrado. Inicia sesión.' });
    });

    it('error genérico con "email" -> copia de email registrado', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('User with this email already exists'));
        expect(await signUpWithEmail(signUpInput)).toEqual({ success: false, error: 'Este email ya está registrado. Inicia sesión.' });
    });

    it('error genérico con "password" -> copia de 8 caracteres', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('Password too short'));
        expect(await signUpWithEmail(signUpInput)).toEqual({ success: false, error: 'La contraseña debe tener al menos 8 caracteres.' });
    });

    it('error desconocido -> mensaje seguro (nunca el texto crudo con secretos)', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('fetch https://api.example.com?token=SECRET123 failed'));
        const result = await signUpWithEmail(signUpInput);
        expect(result.success).toBe(false);
        expect(result.error).not.toContain('SECRET123');
    });

    it('error genérico con "unavailable" -> copia de servicio no disponible', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('Service temporarily unavailable'));
        expect(await signUpWithEmail(signUpInput)).toEqual({ success: false, error: 'El servicio de autenticación no está disponible ahora mismo. Inténtalo de nuevo en unos minutos.' });
    });

    it('sin username en el payload (cuenta antigua) -> se rechaza como inválido antes de auth', async () => {
        const { username: _omit, ...sinUsername } = signUpInput as SignUpFormData;
        const result = await signUpWithEmail(sinUsername as SignUpFormData);
        expect(result.success).toBe(false);
        expect(result.error).toMatch(/usuario/i);
        expect(getAuth).not.toHaveBeenCalled();
    });

    it('respuesta con accountStatus pendiente viaja al front para enrutar a /cuenta-pendiente', async () => {
        callAuthEndpoint.mockResolvedValue({ twoFactorRedirect: false, accountStatus: 'pending' });
        expect(await signUpWithEmail(signUpInput)).toEqual({ success: true, accountStatus: 'pending' });
    });
});

describe('signInWithEmail', () => {
    const input = { email: 'nico@example.com', password: 'super-secreta' } as SignInFormData;

    it('login OK -> success sin serializar la sesión', async () => {
        callAuthEndpoint.mockResolvedValue({ twoFactorRedirect: false });
        expect(await signInWithEmail(input)).toEqual({ success: true });
    });

    it('respuesta con twoFactorRedirect -> señal 2FA, no éxito (el usuario tiene sesión pendiente)', async () => {
        callAuthEndpoint.mockResolvedValue({ twoFactorRedirect: true });
        expect(await signInWithEmail(input)).toEqual({ success: false, twoFactorRequired: true });
    });

    it('error 403 con "two factor" -> señal 2FA', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('Two factor authentication required', 'UNKNOWN_ERROR', 403));
        expect(await signInWithEmail(input)).toEqual({ success: false, twoFactorRequired: true });
    });

    it('error AUTH_ENDPOINT_* pasa la copia segura del endpoint', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('Email o contraseña no válidos. Revisa los datos e inténtalo de nuevo.', 'AUTH_ENDPOINT_ERROR', 401));
        expect(await signInWithEmail(input)).toEqual({ success: false, error: 'Email o contraseña no válidos. Revisa los datos e inténtalo de nuevo.' });
    });

    it('error genérico con "Invalid" -> copia de credenciales inválidas', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('Invalid credentials'));
        expect(await signInWithEmail(input)).toEqual({ success: false, error: 'Email o contraseña no válidos. Revisa los datos e inténtalo de nuevo.' });
    });

    it('sin auth disponible -> AUTH_UNAVAILABLE sin llamar al endpoint', async () => {
        getAuth.mockResolvedValue(null);
        expect(await signInWithEmail(input)).toEqual({ success: false, error: 'El servicio de autenticación no está disponible ahora mismo. Inténtalo de nuevo en unos minutos.' });
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });

    it('error genérico con "invalid" en minúsculas -> copia de credenciales inválidas', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('invalid email or password'));
        expect(await signInWithEmail(input)).toEqual({ success: false, error: 'Email o contraseña no válidos. Revisa los datos e inténtalo de nuevo.' });
    });

    it('error genérico con "temporarily" -> copia de servicio no disponible', async () => {
        callAuthEndpoint.mockRejectedValue(new Error('Service temporarily unavailable'));
        expect(await signInWithEmail(input)).toEqual({ success: false, error: 'El servicio de autenticación no está disponible ahora mismo. Inténtalo de nuevo en unos minutos.' });
    });

    it.each([
        ['AUTH_ENDPOINT_ACCOUNT_PENDING', 'ACCOUNT_PENDING', 'Tu cuenta está pendiente de aprobación. Te avisaremos por email cuando esté activa.'],
        ['AUTH_ENDPOINT_ACCOUNT_REJECTED', 'ACCOUNT_REJECTED', 'Tu solicitud de acceso no fue aprobada.'],
    ])('código %s se traduce al código estable %s para el front', async (upstream, stable, copy) => {
        callAuthEndpoint.mockRejectedValue(new AppError('raw upstream detail', upstream, 403));
        expect(await signInWithEmail(input)).toEqual({ success: false, error: copy, code: stable });
    });
});

describe('verifyTwoFactorTotp', () => {
    const input = { email: 'nico@example.com', password: 'x', totpCode: '123456' };

    it('código válido -> success', async () => {
        callAuthEndpoint.mockResolvedValue({});
        expect(await verifyTwoFactorTotp(input)).toEqual({ success: true });
        expect(callAuthEndpoint).toHaveBeenCalledWith('/two-factor/verify-totp', { code: '123456' });
    });

    it('429/503 -> mensaje seguro del servicio, no el genérico de código', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('Demasiados intentos. Espera un momento antes de volver a intentarlo.', 'AUTH_ENDPOINT_ERROR', 429));
        expect(await verifyTwoFactorTotp(input)).toEqual({ success: false, error: 'Demasiados intentos. Espera un momento antes de volver a intentarlo.' });
    });

    it('código incorrecto -> mensaje de código no válido', async () => {
        callAuthEndpoint.mockRejectedValue(new AppError('INVALID_TOTP', 'AUTH_ENDPOINT_ERROR', 401));
        expect(await verifyTwoFactorTotp(input)).toEqual({ success: false, error: 'Código de autenticación no válido. Inténtalo de nuevo.' });
    });

    it('sin auth disponible -> mensaje seguro sin llamar al endpoint', async () => {
        getAuth.mockResolvedValue(null);
        const result = await verifyTwoFactorTotp(input);
        expect(result.success).toBe(false);
        expect(callAuthEndpoint).not.toHaveBeenCalled();
    });
});

describe('2FA setup y estado', () => {
    it('enableTwoFactorTotp expone solo totpURI y backupCodes', async () => {
        authApi.enableTwoFactor.mockResolvedValue({ totpURI: 'otpauth://totp/x', backupCodes: ['a', 'b'], token: 'RAW_SESSION_TOKEN' });
        const result = await enableTwoFactorTotp({ password: 'super-secreta' });
        expect(result).toEqual({ success: true, data: { totpURI: 'otpauth://totp/x', backupCodes: ['a', 'b'] } });
        expect(JSON.stringify(result)).not.toContain('RAW_SESSION_TOKEN');
    });

    it('enableTwoFactorTotp con contraseña incorrecta -> error seguro', async () => {
        authApi.enableTwoFactor.mockRejectedValue(new AppError('Invalid password', 'AUTH_ENDPOINT_ERROR', 401));
        const result = await enableTwoFactorTotp({ password: 'mala' });
        expect(result.success).toBe(false);
        expect(result.error).toBeTruthy();
    });

    it('activateTwoFactorTotp con código erróneo -> mensaje de código no válido', async () => {
        authApi.verifyTOTP.mockRejectedValue(new AppError('INVALID_TOTP', 'AUTH_ENDPOINT_ERROR', 400));
        expect(await activateTwoFactorTotp({ totpCode: '000000' })).toEqual({ success: false, error: 'Código de autenticación no válido. Inténtalo de nuevo.' });
    });

    it('disableTwoFactor OK -> success; fallo -> error seguro', async () => {
        authApi.disableTwoFactor.mockResolvedValue({});
        expect(await disableTwoFactor({ password: 'super-secreta' })).toEqual({ success: true });
        authApi.disableTwoFactor.mockRejectedValue(new AppError('Invalid password', 'AUTH_ENDPOINT_ERROR', 401));
        expect((await disableTwoFactor({ password: 'mala' })).success).toBe(false);
    });

    it('getTwoFactorStatus refleja twoFactorEnabled del usuario en sesión', async () => {
        authApi.getSession.mockResolvedValue({ user: { twoFactorEnabled: true } });
        expect(await getTwoFactorStatus()).toEqual({ success: true, enabled: true });
        authApi.getSession.mockResolvedValue({ user: {} });
        expect(await getTwoFactorStatus()).toEqual({ success: true, enabled: false });
        authApi.getSession.mockResolvedValue(null);
        expect(await getTwoFactorStatus()).toEqual({ success: true, enabled: false });
    });
});

describe('2FA: auth no disponible', () => {
    it.each([
        ['enableTwoFactorTotp', () => enableTwoFactorTotp({ password: 'x' })],
        ['activateTwoFactorTotp', () => activateTwoFactorTotp({ totpCode: '123456' })],
        ['disableTwoFactor', () => disableTwoFactor({ password: 'x' })],
        ['getTwoFactorStatus', () => getTwoFactorStatus()],
    ])('%s sin auth -> error seguro sin llamar a la API', async (_name, run) => {
        getAuth.mockResolvedValue(null);
        const result = await run();
        expect(result.success).toBe(false);
        expect(result.error).toBeTruthy();
    });
});

describe('signOut', () => {
    it('cierra la sesión', async () => {
        authApi.signOut.mockResolvedValue({});
        expect(await signOut()).toEqual({ success: true });
        expect(authApi.signOut).toHaveBeenCalled();
    });

    it('sin auth disponible -> mensaje accionable', async () => {
        getAuth.mockResolvedValue(null);
        expect((await signOut()).success).toBe(false);
    });

    it('fallo al cerrar -> mensaje accionable', async () => {
        authApi.signOut.mockRejectedValue(new Error('network down'));
        expect(await signOut()).toEqual({ success: false, error: 'No se pudo cerrar la sesión. Recarga la página e inténtalo de nuevo.' });
    });
});
