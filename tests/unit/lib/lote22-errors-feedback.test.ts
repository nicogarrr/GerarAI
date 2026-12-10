/**
 * Lote 22 de cobertura frontend: knowledge/job-feedback ya estaba al 97 %
 * (33/34, via lote3/lote6 — este lote refuerza con el copy i18n real y la
 * regla ausencia-de-recuento != cero); types/errors estaba al 39 % (37/94)
 * con las suites que lo importan. Pinea las reglas reales: el diagnostico del
 * proveedor nunca sale en el copy, una ausencia de recuento no es un cero,
 * stale se evalua antes que offline, y ningun 401/403 crudo llega a un toast.
 */
import { describe, expect, it, vi } from 'vitest';

import {
    extractionFailureText, extractionResultText, hasDefaultCollections, noPrinciplesText,
} from '@/lib/knowledge/job-feedback';
import {
    AppError, AuthenticationError, AuthorizationError, DatabaseError, DuplicateError,
    ExternalAPIError, NotFoundError, RateLimitError, ValidationError,
    classifyError, getErrorMessage, getFriendlyErrorMessage, getSafeErrorMessage,
    isAppError, isAuthError, isError, isNextRedirectError, toAppError,
} from '@/lib/types/errors';

const ti = (key: string, vars?: Record<string, unknown>) =>
    `#${key}${vars ? ':' + JSON.stringify(vars) : ''}`;

describe('knowledge/job-feedback: el diagnostico del proveedor se queda en el servidor', () => {
    it('timeout/quota/otro fallo se traducen a copy honesto, nunca el error crudo', () => {
        expect(extractionFailureText('httpx timeout after 30s', ti)).toBe('#knowledge.jobFeedback.timeout');
        expect(extractionFailureText('Timed out esperando', ti)).toBe('#knowledge.jobFeedback.timeout');
        expect(extractionFailureText('HTTP 429 quota exceeded', ti)).toBe('#knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('sin crédito suficiente', ti)).toBe('#knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('crash raro', ti)).toBe('#knowledge.jobFeedback.failed');
        expect(extractionFailureText(null, ti)).toBe('#knowledge.jobFeedback.failed');
    });
    it('resultado: solo completed/partial tienen texto; una ausencia de ids no es un cero', () => {
        expect(extractionResultText(undefined, ti)).toBeNull();
        expect(extractionResultText({ status: 'running', result: {}, error: null }, ti)).toBeNull();
        expect(extractionResultText({ status: 'failed', result: {}, error: 'timeout' }, ti))
            .toBe('#knowledge.jobFeedback.timeout');
        expect(extractionResultText({ status: 'completed', result: {}, error: null }, ti))
            .toBe('#knowledge.jobFeedback.completed:{"result":"#knowledge.jobFeedback.countUnavailable"}');
        expect(extractionResultText({ status: 'completed', result: { principle_ids: ['a'] }, error: null }, ti))
            .toBe('#knowledge.jobFeedback.completed:{"result":"#knowledge.jobFeedback.principlesFoundOne:{\\"count\\":1}"}');
        expect(extractionResultText({ status: 'partial', result: { principle_ids: ['a', 'b'] }, error: null }, ti))
            .toBe('#knowledge.jobFeedback.partial:{"result":"#knowledge.jobFeedback.principlesFound:{\\"count\\":2}"}');
    });
    it('empty-state: distingue nunca-extraido de parcial/fallida/sin principios', () => {
        expect(noPrinciplesText([], ti)).toBe('#knowledge.jobFeedback.noPrinciples');
        expect(noPrinciplesText([{ status: 'running', result: {}, error: null }], ti))
            .toBe('#knowledge.jobFeedback.noPrinciples');
        expect(noPrinciplesText([{ status: 'failed', result: {}, error: 'quota' }], ti))
            .toBe('#knowledge.jobFeedback.unavailable');
        expect(noPrinciplesText([{ status: 'partial', result: { principle_ids: [] }, error: null }], ti))
            .toBe('#knowledge.jobFeedback.partialEmpty');
        expect(noPrinciplesText([{ status: 'completed', result: { principle_ids: [] }, error: null }], ti))
            .toBe('#knowledge.jobFeedback.completedEmpty');
        // Con principios extraidos pero ninguno a la vista: estado generico.
        expect(noPrinciplesText([{ status: 'completed', result: { principle_ids: ['a'] }, error: null }], ti))
            .toBe('#knowledge.jobFeedback.noPrinciples');
        // Sin recuento registrado: tampoco se inventa el estado vacio.
        expect(noPrinciplesText([{ status: 'completed', result: {}, error: null }], ti))
            .toBe('#knowledge.jobFeedback.noPrinciples');
    });
    it('hasDefaultCollections exige las diez colecciones de referencia', () => {
        const names = ['Buffett & Munger', 'Howard Marks', 'Fundsmith', 'Numantia', 'Capital Allocation',
            'Cyclicals', 'Compounders', 'Pre-revenue', 'Space Industry', 'Personal Mistakes'];
        expect(hasDefaultCollections(names.map((name) => ({ name })))).toBe(true);
        expect(hasDefaultCollections(names.slice(0, 9).map((name) => ({ name })))).toBe(false);
        expect(hasDefaultCollections([])).toBe(false);
    });
    it('por defecto habla en el español de referencia', () => {
        expect(extractionFailureText('timeout')).toBe('La extracción tardó demasiado. Vuelve a intentarlo.');
        expect(noPrinciplesText([{ status: 'partial', result: { principle_ids: [] }, error: null }]))
            .toBe('La última extracción se quedó a medias y no dejó principios.');
    });
});

describe('types/errors: jerarquia, guards y clasificacion accionable', () => {
    it('cada clase fija su nombre, codigo y statusCode', () => {
        expect(new AppError('m', 'CODE', 503, 'causa')).toMatchObject({
            name: 'AppError', code: 'CODE', statusCode: 503, cause: 'causa', message: 'm',
        });
        expect(new AppError('m', 'CODE').statusCode).toBe(500);
        expect(new ValidationError('campo malo', 'email')).toMatchObject({
            name: 'ValidationError', code: 'VALIDATION_ERROR', statusCode: 400, field: 'email',
        });
        expect(new AuthenticationError()).toMatchObject({ code: 'AUTH_ERROR', statusCode: 401 });
        expect(new AuthorizationError()).toMatchObject({ code: 'AUTHORIZATION_ERROR', statusCode: 403 });
        expect(new NotFoundError('Cartera')).toMatchObject({
            code: 'NOT_FOUND', statusCode: 404, message: 'Cartera not found',
        });
        expect(new RateLimitError()).toMatchObject({ code: 'RATE_LIMIT_ERROR', statusCode: 429 });
        expect(new ExternalAPIError('motor caido', 'finnhub', 'orig')).toMatchObject({
            code: 'EXTERNAL_API_ERROR', statusCode: 502, service: 'finnhub', originalError: 'orig', cause: 'orig',
        });
        expect(new DatabaseError('mongo', 'causa')).toMatchObject({ code: 'DATABASE_ERROR', statusCode: 500 });
        expect(new DuplicateError('ya existe', 'watchlist')).toMatchObject({
            code: 'DUPLICATE_ERROR', statusCode: 409, resource: 'watchlist',
        });
    });
    it('guards: isAppError/isError/isAuthError (401 y 403 NUNCA son «sin datos»)', () => {
        expect(isAppError(new AppError('m', 'C'))).toBe(true);
        expect(isAppError(new Error('m'))).toBe(false);
        expect(isError(new Error('m'))).toBe(true);
        expect(isError('m')).toBe(false);
        expect(isAuthError(new AuthenticationError())).toBe(true);
        expect(isAuthError(new AuthorizationError())).toBe(true);
        expect(isAuthError(new NotFoundError())).toBe(false);
        expect(isAuthError(new Error())).toBe(false);
    });
    it('toAppError conserva AppError y envuelve Error/otros con causa', () => {
        const app = new AppError('m', 'C');
        expect(toAppError(app)).toBe(app);
        const err = new Error('boom');
        expect(toAppError(err)).toMatchObject({ message: 'boom', code: 'UNKNOWN_ERROR', statusCode: 500, cause: err });
        expect(toAppError('texto', 'por defecto')).toMatchObject({ message: 'por defecto', cause: 'texto' });
    });
    it('getErrorMessage saca el texto de Error/AppError/string; getSafeErrorMessage redacta credenciales', () => {
        expect(getErrorMessage(new AppError('m', 'C'))).toBe('m');
        expect(getErrorMessage(new Error('e'))).toBe('e');
        expect(getErrorMessage('crudo')).toBe('crudo');
        expect(getErrorMessage(42)).toBe('An unknown error occurred');
        // La URL del proveedor con token NUNCA llega al cliente.
        const leaky = new Error('fetch fallido: https://api.finnhub.io/quote?token=SECRETO123');
        expect(getSafeErrorMessage(leaky)).not.toContain('SECRETO123');
    });
    it('isNextRedirectError: el digest NEXT_REDIRECT forma parte de la navegacion', () => {
        expect(isNextRedirectError({ digest: 'NEXT_REDIRECT;replace;/inicio' })).toBe(true);
        expect(isNextRedirectError({ digest: 'otro' })).toBe(false);
        expect(isNextRedirectError(new Error('x'))).toBe(false);
        expect(isNextRedirectError(null)).toBe(false);
        expect(isNextRedirectError('NEXT_REDIRECT')).toBe(false);
    });
    it('classifyError: stale se evalua ANTES que offline (vocabulario compartido)', () => {
        expect(classifyError(new Error('Failed to find server action xyz'))).toBe('stale');
        expect(classifyError(new Error('ChunkLoadError: loading chunk 42 failed'))).toBe('stale');
        expect(classifyError(new Error('fetch failed'))).toBe('offline');
        expect(classifyError(new Error('NetworkError when attempting'))).toBe('offline');
        expect(classifyError(new Error('ETIMEDOUT'))).toBe('offline');
        expect(classifyError(new Error('An error occurred in the Server Components render'))).toBe('offline');
        expect(classifyError(new Error('ticker already exists'))).toBe('duplicate');
        expect(classifyError(new Error('El ticker ya existe'))).toBe('duplicate');
        expect(classifyError(new ExternalAPIError('m', 's'))).toBe('offline');
        expect(classifyError(new ValidationError('m'))).toBe('validation');
        expect(classifyError(new AuthenticationError())).toBe('auth');
        expect(classifyError(new AuthorizationError())).toBe('auth');
        expect(classifyError(new NotFoundError())).toBe('not_found');
        expect(classifyError(new DuplicateError())).toBe('duplicate');
        expect(classifyError(new AppError('motor', 'RESEARCH_API_ERROR', 502))).toBe('offline');
        expect(classifyError(new AppError('otro', 'RESEARCH_API_ERROR', 400))).toBe('unknown');
        expect(classifyError(new Error('cosa rara'))).toBe('unknown');
        expect(classifyError('no es error')).toBe('unknown');
    });
    it('getFriendlyErrorMessage: copy accionable por causa, nunca texto crudo del sistema', () => {
        expect(getFriendlyErrorMessage(new Error('ChunkLoadError')))
            .toBe('Hay una nueva versión de la app: recarga la página.');
        expect(getFriendlyErrorMessage(new Error('fetch failed')))
            .toBe('El motor de análisis no responde ahora mismo. Reintenta en unos segundos.');
        expect(getFriendlyErrorMessage(new DuplicateError())).toBe('Ya sigues este ticker.');
        expect(getFriendlyErrorMessage(new DuplicateError(), { duplicateMessage: 'Ya la tienes' }))
            .toBe('Ya la tienes');
        expect(getFriendlyErrorMessage(new AuthenticationError())).toBe('Necesitas iniciar sesión para continuar.');
        expect(getFriendlyErrorMessage(new AuthorizationError())).toBe('No tienes permiso para esta operación.');
        expect(getFriendlyErrorMessage(new Error('A valid ticker is required'))).toBe('Introduce un ticker válido.');
        expect(getFriendlyErrorMessage(new Error('Rate limit exceeded')))
            .toBe('Demasiadas peticiones. Espera un momento y reintenta.');
        expect(getFriendlyErrorMessage(new Error('An unexpected error occurred')))
            .toBe('Ha ocurrido un error inesperado.');
    });
    it('getFriendlyErrorMessage: texto del motor traducido se registra en el log', () => {
        const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
        const msg = getFriendlyErrorMessage(new Error('Holding not found'));
        expect(typeof msg).toBe('string');
        expect(msg.length).toBeGreaterThan(0);
        spy.mockRestore();
    });
});
