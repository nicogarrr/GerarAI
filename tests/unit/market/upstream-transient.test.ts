import { describe, expect, it } from 'vitest';
import { isTransientHttpStatus, isTransientUpstreamError } from '@/lib/market/upstream-transient';
import { ExternalAPIError, RateLimitError } from '@/lib/types/errors';

describe('isTransientHttpStatus', () => {
    it.each([429, 408, 425, 500, 502, 503, 504, 599])('%i es transitorio', (status) => {
        expect(isTransientHttpStatus(status)).toBe(true);
    });
    it.each([400, 401, 403, 404, 410, 422, 451])('%i es negativa válida', (status) => {
        expect(isTransientHttpStatus(status)).toBe(false);
    });
    it('un código fuera de 4xx/5xx (1xx-3xx o ausente) se trata como transitorio salvo que no sea numérico', () => {
        expect(isTransientHttpStatus(302)).toBe(true);
        expect(isTransientHttpStatus(399)).toBe(true);
        expect(isTransientHttpStatus(400)).toBe(false);
    });
});

describe('isTransientUpstreamError', () => {
    it('RateLimitError es transitorio', () => {
        expect(isTransientUpstreamError(new RateLimitError('x'))).toBe(true);
    });
    it('ExternalAPIError con 5xx, 429 o 408 es transitorio', () => {
        for (const status of [500, 503, 429, 408]) {
            expect(isTransientUpstreamError(new ExternalAPIError('x', 'finnhub', { status }))).toBe(true);
        }
    });
    it('ExternalAPIError con 403 o 404 es negativa válida', () => {
        for (const status of [403, 404]) {
            expect(isTransientUpstreamError(new ExternalAPIError('x', 'finnhub', { status }))).toBe(false);
        }
    });
    it('ExternalAPIError sin código HTTP (timeout, red, formato) es transitorio', () => {
        expect(isTransientUpstreamError(new ExternalAPIError('t', 'finnhub'))).toBe(true);
        expect(isTransientUpstreamError(new ExternalAPIError('t', 'finnhub', 'cause'))).toBe(true);
        expect(isTransientUpstreamError(new ExternalAPIError('t', 'finnhub', null))).toBe(true);
        expect(isTransientUpstreamError(new ExternalAPIError('t', 'finnhub', { status: '403' }))).toBe(true);
    });
    it('cualquier otro error es transitorio (conservador)', () => {
        expect(isTransientUpstreamError(new Error('boom'))).toBe(true);
        expect(isTransientUpstreamError(undefined)).toBe(true);
    });
});
