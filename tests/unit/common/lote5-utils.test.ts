/**
 * Lote 5 de cobertura frontend: buscador BME local, cookie de sesion
 * better-auth, TTL de access_requests y dominios desechables. Modulos que
 * ningun test importaba (cobertura 0 % medida): market/spanish-search,
 * anonymous-session, access-request-retention y auth/disposable-domains.
 */
import { describe, expect, it } from 'vitest';

import { searchSpanishListings, mergeSpanishListings } from '@/lib/market/spanish-search';
import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { accessRequestTtlSeconds } from '@/lib/access-request-retention';
import { DISPOSABLE_EMAIL_DOMAINS } from '@/lib/auth/disposable-domains';

describe('market/spanish-search', () => {
    it('busca por simbolo, nombre o alias sin diacriticos; minimo 2 caracteres', () => {
        expect(searchSpanishListings('I')).toEqual([]);
        expect(searchSpanishListings('')).toEqual([]);
        const iberdrola = searchSpanishListings('Iberdrola');
        expect(iberdrola.length).toBeGreaterThan(0);
        expect(iberdrola[0]).toMatchObject({ exchange: 'BME', type: 'Common Stock', isInWatchlist: false });
        // Con tilde encuentra lo mismo que sin tilde.
        expect(searchSpanishListings('Iberdróla').map((r) => r.symbol))
            .toEqual(searchSpanishListings('Iberdrola').map((r) => r.symbol));
        const san = searchSpanishListings('SAN');
        expect(san.some((r) => r.symbol === 'SAN.MC')).toBe(true);
        // Tope de 15 resultados.
        expect(searchSpanishListings('SA').length).toBeLessThanOrEqual(15);
        // Mutante muerto: si el umbral de longitud pasara de < 2 a < 3, las
        // busquedas de 2 caracteres se vaciarian. «SA» y «TE» SIEMPRE dan
        // resultados (Santander/Sabadell, Telefonica).
        expect(searchSpanishListings('SA').length).toBeGreaterThan(0);
        expect(searchSpanishListings('TE').some((r) => r.symbol === 'TEF.MC')).toBe(true);
    });

    it('merge: preferidos locales primero, luego remotos, dedup por simbolo y tope 15', () => {
        const local = [
            { symbol: 'SAN.MC', name: 'Banco Santander', exchange: 'BME', type: 'Common Stock', isInWatchlist: false },
            { symbol: 'BBVA.MC', name: 'BBVA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false },
        ] as never[];
        const remote = [
            { symbol: 'SAN.MC', name: 'Santander dup', exchange: 'BME', type: 'Common Stock', isInWatchlist: false },
            { symbol: 'TEF.MC', name: 'Telefonica', exchange: 'BME', type: 'Common Stock', isInWatchlist: false },
        ] as never[];
        const out = mergeSpanishListings('santander', local, remote);
        // SAN.MC es preferido (nombre empieza por la consulta) y aparece una vez.
        expect(out.filter((r) => r.symbol === 'SAN.MC')).toHaveLength(1);
        expect(out[0].symbol).toBe('SAN.MC');
        expect(out.some((r) => r.symbol === 'TEF.MC')).toBe(true);
        expect(out.some((r) => r.symbol === 'BBVA.MC')).toBe(true);
        // Consulta que no es prefijo de nada: sin preferidos, manda el orden remoto.
        const neutro = mergeSpanishListings('zzz', local, remote);
        expect(neutro[0].symbol).toBe('SAN.MC');
        expect(neutro.map((r) => r.symbol)).toEqual(['SAN.MC', 'TEF.MC', 'BBVA.MC']);
        expect(neutro.length).toBeLessThanOrEqual(15);
    });
});

describe('anonymous-session', () => {
    const headers = (cookie: string | null) => ({ get: (name: string) => (name === 'cookie' ? cookie : null) });

    it('sin cookie o sin cookie de sesion: no se paga la validacion', async () => {
        let calls = 0;
        const read = async () => { calls++; return { user: 'x' }; };
        expect(await readSessionWhenCookies(headers(null), read)).toBeNull();
        expect(await readSessionWhenCookies(headers(''), read)).toBeNull();
        expect(await readSessionWhenCookies(headers('  '), read)).toBeNull();
        // Una cookie cualquiera (idioma) NO es sesion.
        expect(await readSessionWhenCookies(headers('gerarai_locale=es'), read)).toBeNull();
        expect(calls).toBe(0);
    });

    it('con cookie de sesion better-auth (con prefijo o troceada) si se lee', async () => {
        let calls = 0;
        const read = async () => { calls++; return { user: 'x' }; };
        expect(await readSessionWhenCookies(headers('better-auth.session_token=abc'), read)).toEqual({ user: 'x' });
        expect(await readSessionWhenCookies(headers('__Secure-better-auth.session_token=abc'), read)).toEqual({ user: 'x' });
        expect(await readSessionWhenCookies(headers('gerarai_locale=es; better-auth.session_token.0=part'), read)).toEqual({ user: 'x' });
        // Partes raras de la cabecera (vacias, sin nombre) no rompen la deteccion.
        expect(await readSessionWhenCookies(headers('=v; ; better-auth.session_token=y'), read)).toEqual({ user: 'x' });
        expect(calls).toBe(4);
    });
});

describe('access-request-retention', () => {
    it('TTL apagado por defecto: null (no borrar documentos existentes)', () => {
        expect(accessRequestTtlSeconds({})).toBeNull();
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'false' })).toBeNull();
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: '1' })).toBeNull();
    });

    it('encendido: segundos de la ventana; invalido o <=0 cae a 365 dias', () => {
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'true', ACCESS_REQUEST_RETENTION_DAYS: '30' }))
            .toBe(30 * 86_400);
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'true' })).toBe(365 * 86_400);
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'true', ACCESS_REQUEST_RETENTION_DAYS: 'abc' }))
            .toBe(365 * 86_400);
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'true', ACCESS_REQUEST_RETENTION_DAYS: '0' }))
            .toBe(365 * 86_400);
        expect(accessRequestTtlSeconds({ ACCESS_REQUEST_TTL_ENABLED: 'true', ACCESS_REQUEST_RETENTION_DAYS: '-5' }))
            .toBe(365 * 86_400);
    });
});

describe('auth/disposable-domains', () => {
    it('contiene los clasicos y ninguna entrada vacia ni con mayusculas', () => {
        expect(DISPOSABLE_EMAIL_DOMAINS.has('mailinator.com')).toBe(true);
        expect(DISPOSABLE_EMAIL_DOMAINS.has('yopmail.com')).toBe(true);
        expect(DISPOSABLE_EMAIL_DOMAINS.has('10minutemail.com')).toBe(true);
        expect(DISPOSABLE_EMAIL_DOMAINS.has('gmail.com')).toBe(false);
        for (const domain of DISPOSABLE_EMAIL_DOMAINS) {
            expect(domain).toBe(domain.toLowerCase());
            expect(domain).toMatch(/^[a-z0-9.-]+\.[a-z]{2,}$/);
        }
    });
});
