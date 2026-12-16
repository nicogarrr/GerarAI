// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { authComponentStatus, authRuntimeCheck } from '@/lib/system/auth-status';

/**
 * /estado no monitorizaba el acceso (auditoría experto 2026-12-15): decía
 * «web operativa (13 de 15)» con el login roto por orígenes de confianza.
 * La sonda valida configuración sin credenciales: ni POST de login (cupo
 * anti-fuerza-bruta) ni tocar el código de auth.
 */
const SECRET = 'x'.repeat(40);

describe('authComponentStatus', () => {
    it('producción con canónico y www de confianza: ok', () => {
        expect(authComponentStatus({
            NODE_ENV: 'production',
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_URL: 'https://gerarai.es',
            SITE_TRUSTED_HOSTS: 'www.gerarai.es',
            BETTER_AUTH_SECRET: SECRET,
        })).toBe('ok');
    });

    it('producción sin www de confianza: degradado (login desde www roto)', () => {
        expect(authComponentStatus({
            NODE_ENV: 'production',
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_URL: 'https://gerarai.es',
            BETTER_AUTH_SECRET: SECRET,
        })).toBe('degraded');
    });

    it('producción con URL pública http o secreto corto: degradado', () => {
        const base = {
            NODE_ENV: 'production',
            SITE_TRUSTED_HOSTS: 'www.gerarai.es',
            BETTER_AUTH_SECRET: SECRET,
        };
        expect(authComponentStatus({ ...base, NEXT_PUBLIC_SITE_URL: 'http://gerarai.es' }))
            .toBe('degraded');
        expect(authComponentStatus({
            ...base,
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_SECRET: 'corto',
        })).toBe('degraded');
    });

    it('URL de auth mal formada: degradado, nunca ok por omisión', () => {
        expect(authComponentStatus({
            NODE_ENV: 'production',
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_URL: 'no-es-una-url',
            SITE_TRUSTED_HOSTS: 'www.gerarai.es',
            BETTER_AUTH_SECRET: SECRET,
        })).toBe('degraded');
    });

    it('desarrollo en localhost: ok sin exigir www ni secreto de producción', () => {
        expect(authComponentStatus({ NODE_ENV: 'development' })).toBe('ok');
        expect(authComponentStatus({ NODE_ENV: 'test' })).toBe('ok');
    });
});

describe('authRuntimeCheck (puerta runtime, 15-dic-2026)', () => {
    const PROD = {
        NODE_ENV: 'production',
        NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
        BETTER_AUTH_URL: 'https://gerarai.es',
        SITE_TRUSTED_HOSTS: 'www.gerarai.es',
        BETTER_AUTH_SECRET: SECRET,
    };
    const handlerOk = async () => ({
        handler: async (request: Request) => {
            expect(new URL(request.url).pathname).toBe('/api/auth/ok');
            expect(request.method).toBe('GET');
            return Response.json({ ok: true });
        },
    });

    it('producción con handler vivo: ok', async () => {
        await expect(authRuntimeCheck(PROD, handlerOk)).resolves.toBe('ok');
    });

    it('handler que explota al construirse (ReferenceError 15-dic): error:runtime', async () => {
        const roto = async () => { throw new ReferenceError('trustedSiteOrigins is not defined'); };
        await expect(authRuntimeCheck(PROD, roto)).resolves.toBe('error:runtime');
    });

    it('handler que responde 500: error:runtime, nunca ok', async () => {
        const cinco = async () => ({ handler: async () => new Response('err', { status: 500 }) });
        await expect(authRuntimeCheck(PROD, cinco)).resolves.toBe('error:runtime');
    });

    it('configuración rota: error:config sin ni cargar el handler', async () => {
        let cargado = false;
        const espia = async () => { cargado = true; return handlerOk(); };
        await expect(authRuntimeCheck({ ...PROD, SITE_TRUSTED_HOSTS: '' }, espia))
            .resolves.toBe('error:config');
        expect(cargado).toBe(false);
    });

    it('fuera de producción manda la configuración, sin handler', async () => {
        const roto = async () => { throw new Error('sin mongo en tests'); };
        await expect(authRuntimeCheck({ NODE_ENV: 'test' }, roto)).resolves.toBe('ok');
    });
});
