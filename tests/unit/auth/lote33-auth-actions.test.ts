/**
 * Lote 33 de cobertura frontend: actions/auth (alta, entrada, 2FA, salida).
 * Antes medido: 0/119 en main (todas las suites mockean estas acciones).
 * Se pinean las decisiones de la frontera, no better-auth.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    getAuth: vi.fn(),
    callAuthEndpoint: vi.fn(),
    headers: vi.fn(async () => new Headers()),
    authEndpointErrorMessage: vi.fn((e: { code: string }) => `endpoint:${e.code}`),
    getT: vi.fn(async () => (key: string) => key),
}));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: mocks.getAuth }));
vi.mock('@/lib/auth/endpoint', () => ({ callAuthEndpoint: mocks.callAuthEndpoint }));
vi.mock('next/headers', () => ({ headers: mocks.headers, cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/auth/endpoint-messages', () => ({ authEndpointErrorMessage: mocks.authEndpointErrorMessage }));
vi.mock('@/lib/i18n/server', () => ({ getT: mocks.getT }));

import {
    activateTwoFactorTotp, disableTwoFactor, enableTwoFactorTotp,
    getTwoFactorStatus, signInWithEmail, signOut, signUpWithEmail,
    verifyTwoFactorTotp,
} from '@/lib/actions/auth.actions';
import { AppError } from '@/lib/types/errors';

const authApi = {
    enableTwoFactor: vi.fn(async () => ({ totpURI: 'otpauth://x', backupCodes: ['c1', 'c2'] })),
    verifyTOTP: vi.fn(async () => ({})),
    disableTwoFactor: vi.fn(async () => ({})),
    getSession: vi.fn(async (): Promise<{ user: { twoFactorEnabled?: boolean } }> => ({ user: { twoFactorEnabled: true } })),
    signOut: vi.fn(async () => ({})),
};
const SIGNUP = { email: 'a@b.co', password: 'secreto-largo', fullName: 'Ana',
    username: 'anita', country: 'ES', acceptTerms: true, website: '', formToken: 'tok' };

beforeEach(() => {
    vi.clearAllMocks();
    mocks.getAuth.mockResolvedValue({ api: authApi });
    mocks.callAuthEndpoint.mockResolvedValue({});
    vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('signUpWithEmail: la politica se aplica antes de tocar el endpoint', () => {
    it('sin aceptacion legal o username invalido -> error sin llamar al endpoint', async () => {
        expect(await signUpWithEmail({ ...SIGNUP, acceptTerms: false }))
            .toEqual({ success: false, error: 'auth.signUp.acceptTermsRequired' });
        expect(await signUpWithEmail({ ...SIGNUP, username: 'x' }))
            .toEqual({ success: false, error: 'auth.endpointErrors.usernameInvalid' });
        expect(mocks.callAuthEndpoint).not.toHaveBeenCalled();
    });
    it('alta ok: pais y aceptacion viajan; accountStatus pending enruta; el bearer jamas se serializa', async () => {
        mocks.callAuthEndpoint.mockResolvedValueOnce({ accountStatus: 'pending' });
        const out = await signUpWithEmail(SIGNUP);
        expect(out).toEqual({ success: true, accountStatus: 'pending' });
        expect(mocks.callAuthEndpoint).toHaveBeenCalledWith('/sign-up/email',
            expect.objectContaining({ email: 'a@b.co', country: 'ES', acceptTerms: true, username: 'anita' }));
        mocks.callAuthEndpoint.mockResolvedValueOnce({});
        expect(await signUpWithEmail(SIGNUP)).toEqual({ success: true });
    });
    it('error AUTH_ENDPOINT_* -> copia segura del endpoint (nunca reinterpretar por subcadenas)', async () => {
        mocks.callAuthEndpoint.mockRejectedValueOnce(new AppError('Email already exists', 'AUTH_ENDPOINT_EMAIL_EXISTS', 409));
        expect(await signUpWithEmail(SIGNUP))
            .toEqual({ success: false, error: 'endpoint:AUTH_ENDPOINT_EMAIL_EXISTS' });
    });
    it('error generico se traduce por causa; motor ausente -> authUnavailable', async () => {
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('Invalid password format'));
        expect(await signUpWithEmail(SIGNUP))
            .toEqual({ success: false, error: 'errors.backend.passwordTooShort' });
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('email problem'));
        expect(await signUpWithEmail(SIGNUP))
            .toEqual({ success: false, error: 'errors.backend.emailAlreadyRegistered' });
        mocks.getAuth.mockResolvedValueOnce(null);
        expect(await signUpWithEmail(SIGNUP))
            .toEqual({ success: false, error: 'errors.backend.authUnavailable' });
    });
});

describe('signInWithEmail: 2FA nunca es un exito sin sesion', () => {
    it('twoFactorRedirect -> { success:false, twoFactorRequired:true } (el bug del bucle de login)', async () => {
        mocks.callAuthEndpoint.mockResolvedValueOnce({ twoFactorRedirect: true });
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, twoFactorRequired: true });
    });
    it('entrada ok -> success sin serializar la respuesta (bearer en cookie HttpOnly)', async () => {
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' })).toEqual({ success: true });
    });
    it('cuenta pendiente/rechazada llevan codigo estable; otros errores de endpoint no', async () => {
        mocks.callAuthEndpoint.mockRejectedValueOnce(new AppError('pending', 'AUTH_ENDPOINT_ACCOUNT_PENDING', 403));
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, error: 'endpoint:AUTH_ENDPOINT_ACCOUNT_PENDING', code: 'ACCOUNT_PENDING' });
        mocks.callAuthEndpoint.mockRejectedValueOnce(new AppError('rejected', 'AUTH_ENDPOINT_ACCOUNT_REJECTED', 403));
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, error: 'endpoint:AUTH_ENDPOINT_ACCOUNT_REJECTED', code: 'ACCOUNT_REJECTED' });
        mocks.callAuthEndpoint.mockRejectedValueOnce(new AppError('otro', 'AUTH_ENDPOINT_X', 400));
        const out = await signInWithEmail({ email: 'a@b.co', password: 'x' });
        expect(out).toEqual({ success: false, error: 'endpoint:AUTH_ENDPOINT_X' });
        expect('code' in out).toBe(false);
    });
    it('403 por 2FA (texto) -> senal de TOTP; invalido -> credenciales; otro -> generico seguro', async () => {
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('TWO FACTOR required'));
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, twoFactorRequired: true });
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('Invalid credentials'));
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, error: 'errors.backend.invalidCredentialsLong' });
        mocks.getAuth.mockResolvedValueOnce(null);
        expect(await signInWithEmail({ email: 'a@b.co', password: 'x' }))
            .toEqual({ success: false, error: 'errors.backend.authUnavailable' });
    });
});

describe('2FA y salida', () => {
    it('verifyTwoFactorTotp: la sesion pendiente viaja en cookies; 429/503 -> mensaje seguro, otro -> TOTP invalido', async () => {
        expect(await verifyTwoFactorTotp({ email: 'a', password: 'b', totpCode: '123456' }))
            .toEqual({ success: true });
        expect(mocks.callAuthEndpoint).toHaveBeenCalledWith('/two-factor/verify-totp', { code: '123456' });
        mocks.callAuthEndpoint.mockRejectedValueOnce(new AppError('rate', 'X', 429));
        expect((await verifyTwoFactorTotp({ email: 'a', password: 'b', totpCode: '1' })).error).toBe('rate');
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('bad code'));
        expect((await verifyTwoFactorTotp({ email: 'a', password: 'b', totpCode: '1' })).error)
            .toBe('errors.backend.invalidTotp');
    });
    it('enable/activate/disable: contrato de datos y copia de error de cada uno', async () => {
        expect(await enableTwoFactorTotp({ password: 'p' }))
            .toEqual({ success: true, data: { totpURI: 'otpauth://x', backupCodes: ['c1', 'c2'] } });
        authApi.enableTwoFactor.mockRejectedValueOnce(new Error('motor caido'));
        expect((await enableTwoFactorTotp({ password: 'p' })).error).toBe('motor caido');
        expect(await activateTwoFactorTotp({ totpCode: '1' })).toEqual({ success: true });
        authApi.verifyTOTP.mockRejectedValueOnce(new Error('bad'));
        expect((await activateTwoFactorTotp({ totpCode: '1' })).error).toBe('errors.backend.invalidTotp');
        expect(await disableTwoFactor({ password: 'p' })).toEqual({ success: true });
        authApi.disableTwoFactor.mockRejectedValueOnce(new Error('caido'));
        expect((await disableTwoFactor({ password: 'p' })).error).toBe('caido');
    });
    it('error generico sin subcadena conocida -> mensaje seguro tal cual (ramas else)', async () => {
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('boom raro'));
        expect((await signUpWithEmail(SIGNUP)).error).toBe('boom raro');
        mocks.callAuthEndpoint.mockRejectedValueOnce(new Error('boom raro'));
        expect((await signInWithEmail({ email: 'a@b.co', password: 'x' })).error).toBe('boom raro');
    });
    it('motor ausente: TODAS las operaciones responden con su copia, ninguna lanza', async () => {
        mocks.getAuth.mockResolvedValue(null);
        expect((await verifyTwoFactorTotp({ email: 'a', password: 'b', totpCode: '1' })).error).toBeDefined();
        expect((await enableTwoFactorTotp({ password: 'p' })).error).toBe('errors.backend.authUnavailable');
        expect((await activateTwoFactorTotp({ totpCode: '1' })).error).toBe('errors.backend.invalidTotp');
        expect((await disableTwoFactor({ password: 'p' })).error).toBe('errors.backend.authUnavailable');
        expect((await getTwoFactorStatus()).error).toBe('errors.backend.authUnavailable');
        expect((await signOut()).error).toBe('errors.backend.signOutFailed');
    });
    it('getTwoFactorStatus mapea el flag a booleano; signOut con su copia de error', async () => {
        expect(await getTwoFactorStatus()).toEqual({ success: true, enabled: true });
        authApi.getSession.mockResolvedValueOnce({ user: {} });
        expect(await getTwoFactorStatus()).toEqual({ success: true, enabled: false });
        authApi.getSession.mockRejectedValueOnce(new Error('caido'));
        expect((await getTwoFactorStatus()).error).toBe('caido');
        expect(await signOut()).toEqual({ success: true });
        authApi.signOut.mockRejectedValueOnce(new Error('caido'));
        expect((await signOut()).error).toBe('errors.backend.signOutFailed');
    });
});
