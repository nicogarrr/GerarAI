/**
 * Propiedad fast-check (#6840): solo una negativa valida es cacheable.
 *
 * El bug: la cache negativa de cotizaciones recordaba tambien 429, 5xx,
 * timeouts y fallos de red, escondiendo un dato real hasta el TTL. El fix
 * clasifica: transitorio = 5xx, 408/425/429, <400, o error sin codigo
 * (conservador); negativa valida = 4xx restante.
 *
 * Propiedad: para cualquier status entero, isTransientHttpStatus equivale
 * exactamente a (status >= 500 || status in {408,425,429} || status < 400);
 * en particular NINGUN 4xx ordinario (400-499 fuera del trio) es transitorio
 * y NINGUN 5xx deja de serlo. Errores sin status numerico siempre
 * transitorios (conservador: no se cachea lo que no se sabe).
 *
 * Mutante que la rompe: tratar el 429 como negativa valida (el bug
 * original) o exigir status en un ExternalAPIError (los sin codigo dejarian
 * de ser transitorios).
 */
import { describe, expect, it } from 'vitest';
import fc from 'fast-check';

import { isTransientHttpStatus, isTransientUpstreamError } from '@/lib/market/upstream-transient';
import { ExternalAPIError, RateLimitError } from '@/lib/types/errors';

describe('isTransientHttpStatus (propiedad #6840)', () => {
    it('equivale a la especificacion para cualquier status entero', () => {
        // Los bordes se muestrean SIEMPRE: con un entero uniforme en
        // [-1000, 2000] acertar 429 es ~3 % por corrida y un mutante que lo
        // quite del trio pasaria por suerte de muestreo (comprobado).
        const status = fc.oneof(
            fc.constantFrom(399, 400, 403, 404, 407, 408, 425, 429, 430, 499, 500, 502, 599, 600),
            fc.integer({ min: -1000, max: 2000 }),
        );
        fc.assert(
            fc.property(status, (s) => {
                const expected = s >= 500 || s === 408 || s === 425 || s === 429 || s < 400;
                expect(isTransientHttpStatus(s)).toBe(expected);
            }),
        );
    });

    it('ningun 4xx fuera de 408/425/429 es transitorio (negativa valida cacheable)', () => {
        fc.assert(
            fc.property(
                fc.integer({ min: 400, max: 499 }).filter((s) => s !== 408 && s !== 425 && s !== 429),
                (status) => {
                    expect(isTransientHttpStatus(status)).toBe(false);
                },
            ),
        );
    });

    it('todo 5xx es transitorio', () => {
        fc.assert(
            fc.property(fc.integer({ min: 500, max: 599 }), (status) => {
                expect(isTransientHttpStatus(status)).toBe(true);
            }),
        );
    });
});

describe('isTransientUpstreamError (propiedad #6840)', () => {
    it('RateLimitError y errores desconocidos siempre transitorios', () => {
        fc.assert(
            fc.property(fc.string(), fc.anything(), (message, unknownError) => {
                expect(isTransientUpstreamError(new RateLimitError(message))).toBe(true);
                expect(isTransientUpstreamError(unknownError)).toBe(true);
            }),
        );
    });

    it('ExternalAPIError sin status numerico es transitorio (conservador)', () => {
        fc.assert(
            fc.property(fc.string(), (message) => {
                expect(isTransientUpstreamError(new ExternalAPIError(message, 'test-svc'))).toBe(true);
            }),
        );
    });
});
