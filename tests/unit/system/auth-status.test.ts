// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { authComponentStatus } from '@/lib/system/auth-status';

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
