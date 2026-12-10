import { describe, expect, it } from 'vitest';
import {
    AppError, AuthenticationError, AuthorizationError, DatabaseError, DuplicateError,
    ExternalAPIError, NotFoundError, RateLimitError, ValidationError,
    classifyError, getErrorMessage, getFriendlyErrorMessage, getSafeErrorMessage,
    isAppError, isAuthError, isError, isNextRedirectError, toAppError,
} from '@/lib/types/errors';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator('es');

describe('lote 14: constructores de errores con su codigo y estado', () => {
    it('cada subclase fija codigo, statusCode y nombre', () => {
        expect(new AuthenticationError()).toMatchObject({ code: 'AUTH_ERROR', statusCode: 401, name: 'AuthenticationError', message: 'Authentication failed' });
        expect(new AuthorizationError()).toMatchObject({ code: 'AUTHORIZATION_ERROR', statusCode: 403, name: 'AuthorizationError', message: 'Access denied' });
        expect(new RateLimitError()).toMatchObject({ code: 'RATE_LIMIT_ERROR', statusCode: 429, name: 'RateLimitError' });
        expect(new DatabaseError('caida', new Error('pg'))).toMatchObject({ code: 'DATABASE_ERROR', statusCode: 500, name: 'DatabaseError' });
        expect(new NotFoundError('Cartera')).toMatchObject({ code: 'NOT_FOUND', statusCode: 404, message: 'Cartera not found' });
        expect(new DuplicateError()).toMatchObject({ code: 'DUPLICATE_ERROR', statusCode: 409, name: 'DuplicateError' });
        expect(new DuplicateError('ya esta', 'watchlist').resource).toBe('watchlist');
        expect(new ValidationError('mal', 'email')).toMatchObject({ code: 'VALIDATION_ERROR', statusCode: 400, field: 'email' });
        const externo = new ExternalAPIError('fallo finnhub', 'finnhub', new Error('502'));
        expect(externo).toMatchObject({ code: 'EXTERNAL_API_ERROR', statusCode: 502, service: 'finnhub' });
        expect(externo.originalError).toBeInstanceOf(Error);
    });
});

describe('lote 14: guards y conversiones', () => {
    it('isAppError / isError distinguen instancias', () => {
        expect(isAppError(new AppError('x', 'X'))).toBe(true);
        expect(isAppError(new Error('x'))).toBe(false);
        expect(isError(new Error('x'))).toBe(true);
        expect(isError('x')).toBe(false);
    });
    it('isAuthError solo 401/403: nunca se traduce a estado vacio', () => {
        expect(isAuthError(new AuthenticationError())).toBe(true);
        expect(isAuthError(new AuthorizationError())).toBe(true);
        expect(isAuthError(new ValidationError('mal'))).toBe(false);
        expect(isAuthError(new Error('x'))).toBe(false);
    });
    it('toAppError: AppError pasa tal cual, Error se envuelve, resto con mensaje por defecto', () => {
        const propio = new ValidationError('mal');
        expect(toAppError(propio)).toBe(propio);
        const envuelto = toAppError(new Error('boom'));
        expect(envuelto).toMatchObject({ message: 'boom', code: 'UNKNOWN_ERROR', statusCode: 500 });
        expect(envuelto.cause).toBeInstanceOf(Error);
        expect(toAppError(42, 'mensaje propio').message).toBe('mensaje propio');
        expect(toAppError(42).message).toBe('An unexpected error occurred');
    });
    it('getErrorMessage: AppError/Error/string/objeto', () => {
        expect(getErrorMessage(new AppError('a', 'X'))).toBe('a');
        expect(getErrorMessage(new Error('b'))).toBe('b');
        expect(getErrorMessage('texto')).toBe('texto');
        expect(getErrorMessage({ raro: true })).toBe('An unknown error occurred');
    });
    it('getSafeErrorMessage redacta credenciales de la URL del proveedor', () => {
        const seguro = getSafeErrorMessage(new Error('fetch https://finnhub.io/api/v1/quote?token=SECRETO123 fallo'));
        expect(seguro).not.toContain('SECRETO123');
        expect(seguro).toContain('REDACTED');
        expect(getSafeErrorMessage(new Error('postgres://user:passwordSuperSecreta@host/db'))).not.toContain('passwordSuperSecreta');
    });
});

describe('lote 14: isNextRedirectError', () => {
    it('digest NEXT_REDIRECT si; nulos, no objetos y otros digests no', () => {
        expect(isNextRedirectError({ digest: 'NEXT_REDIRECT;replace;/inicio' })).toBe(true);
        expect(isNextRedirectError(null)).toBe(false);
        expect(isNextRedirectError('NEXT_REDIRECT')).toBe(false);
        expect(isNextRedirectError({ digest: 42 })).toBe(false);
        expect(isNextRedirectError({ digest: 'NEXT_NOT_FOUND' })).toBe(false);
    });
});

describe('lote 14: classifyError', () => {
    it('por codigo de AppError', () => {
        expect(classifyError(new ExternalAPIError('x', 'finnhub'))).toBe('offline');
        expect(classifyError(new AppError('x', 'RESEARCH_API_ERROR', 502))).toBe('offline');
        expect(classifyError(new AppError('x', 'RESEARCH_API_ERROR', 400))).toBe('unknown');
        expect(classifyError(new ValidationError('x'))).toBe('validation');
        expect(classifyError(new AuthenticationError())).toBe('auth');
        expect(classifyError(new AuthorizationError())).toBe('auth');
        expect(classifyError(new NotFoundError())).toBe('not_found');
        expect(classifyError(new DuplicateError())).toBe('duplicate');
    });
    it('por marcadores del mensaje: stale antes que offline', () => {
        expect(classifyError(new Error('Failed to find Server Action "abc"'))).toBe('stale');
        expect(classifyError(new Error('ChunkLoadError: loading chunk 42 failed'))).toBe('stale');
        expect(classifyError(new Error('An error occurred in the Server Components render (digest: 123)'))).toBe('offline');
        expect(classifyError(new Error('fetch failed'))).toBe('offline');
        expect(classifyError(new Error('ETIMEDOUT'))).toBe('offline');
        expect(classifyError(new Error('research engine unavailable'))).toBe('offline');
        expect(classifyError(new Error('Este elemento ya existe'))).toBe('duplicate');
        expect(classifyError(new Error('already following this ticker'))).toBe('duplicate');
        expect(classifyError(new Error('cualquier otra cosa'))).toBe('unknown');
    });
});

describe('lote 14: getFriendlyErrorMessage', () => {
    it('stale y offline tienen mensaje accionable propio', () => {
        expect(getFriendlyErrorMessage(new Error('loading chunk 7 failed'))).toBe(t('errors.friendly.stale'));
        expect(getFriendlyErrorMessage(new Error('fetch failed'))).toBe(t('errors.friendly.offline'));
    });
    it('duplicado: mensaje propio de la opcion o el generico', () => {
        expect(getFriendlyErrorMessage(new DuplicateError(), { duplicateMessage: 'Ya sigues ASTS' })).toBe('Ya sigues ASTS');
        expect(getFriendlyErrorMessage(new DuplicateError())).toBe(t('errors.friendly.duplicateTicker'));
    });
    it('auth por codigo: 401 inicia sesion, 403 prohibido', () => {
        expect(getFriendlyErrorMessage(new AuthenticationError())).toBe(t('errors.friendly.signIn'));
        expect(getFriendlyErrorMessage(new AuthorizationError())).toBe(t('errors.friendly.forbidden'));
    });
    it('traducciones de mensajes habituales del backend', () => {
        expect(getFriendlyErrorMessage(new Error('A valid ticker is required'))).toBe(t('errors.friendly.invalidTicker'));
        expect(getFriendlyErrorMessage(new Error('invalid alert id'))).toBe(t('errors.friendly.invalidAlertId'));
        expect(getFriendlyErrorMessage(new Error('rate limit exceeded'))).toBe(t('errors.friendly.rateLimit'));
        expect(getFriendlyErrorMessage(new Error('an unexpected error occurred'))).toBe(t('errors.friendly.unexpected'));
        // 'unexpected response' se clasifica offline ANTES de las traducciones:
        // el contrato real es el aviso de motor caido, no la clave engineDown.
        expect(getFriendlyErrorMessage(new Error('unexpected response from engine'))).toBe(t('errors.friendly.offline'));
    });
    it('locale en: los mensajes salen en ingles', () => {
        expect(getFriendlyErrorMessage(new Error('fetch failed'), { locale: 'en' })).toBe(createTranslator('en')('errors.friendly.offline'));
    });
});
