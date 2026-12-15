// @vitest-environment node
import { generateKeyPairSync, verify } from 'node:crypto';
import { describe, expect, it, vi } from 'vitest';
import {
    configuredOAuthProviderIds,
    oauthProviderFromCallback,
    providerEmailVerified,
    resolveOAuthProviders,
    sanitizeOAuthName,
} from '@/lib/auth/oauth-providers';
import { appleClientSecret, buildSocialProviders, oauthTrustedOrigins } from '@/lib/better-auth/oauth';
import { buildAuthRateLimit } from '@/lib/better-auth/rate-limit';

describe('resolveOAuthProviders: solo proveedores con credenciales completas', () => {
    it('sin entorno no hay proveedores ni botones', () => {
        expect(resolveOAuthProviders({})).toEqual([]);
        expect(configuredOAuthProviderIds({})).toEqual([]);
        expect(buildSocialProviders({})).toBeUndefined();
        expect(oauthTrustedOrigins({})).toEqual([]);
    });

    it('credencial a medias no activa el proveedor', () => {
        expect(configuredOAuthProviderIds({ GOOGLE_CLIENT_ID: 'id' })).toEqual([]);
        expect(configuredOAuthProviderIds({ GOOGLE_CLIENT_SECRET: 'secret' })).toEqual([]);
        expect(configuredOAuthProviderIds({ APPLE_CLIENT_ID: 'es.gerarai.signin' })).toEqual([]);
        expect(configuredOAuthProviderIds({
            APPLE_CLIENT_ID: 'es.gerarai.signin',
            APPLE_TEAM_ID: 'TEAM123456',
            APPLE_KEY_ID: 'KEY1234567',
        })).toEqual([]);
        expect(configuredOAuthProviderIds({ GITHUB_CLIENT_ID: '  ', GITHUB_CLIENT_SECRET: 'x' })).toEqual([]);
    });

    it('google y github con id+secret; orden google, apple, github', () => {
        const env = {
            GITHUB_CLIENT_ID: 'gh-id',
            GITHUB_CLIENT_SECRET: 'gh-secret',
            GOOGLE_CLIENT_ID: 'g-id',
            GOOGLE_CLIENT_SECRET: 'g-secret',
            APPLE_CLIENT_ID: 'es.gerarai.signin',
            APPLE_CLIENT_SECRET: 'jwt-pregenerado',
        };
        expect(configuredOAuthProviderIds(env)).toEqual(['google', 'apple', 'github']);
        const providers = buildSocialProviders(env);
        expect(providers?.google).toMatchObject({ clientId: 'g-id', requireEmailVerification: true });
        expect(providers?.github).toMatchObject({ clientId: 'gh-id', requireEmailVerification: true });
        expect(providers?.apple).toMatchObject({ clientId: 'es.gerarai.signin', clientSecret: 'jwt-pregenerado' });
        expect(oauthTrustedOrigins(env)).toEqual(['https://appleid.apple.com']);
    });

    it('apple con clave .p8: firma el client secret y lo renueva por getter', () => {
        const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
        const pem = privateKey.export({ type: 'pkcs8', format: 'pem' }).toString();
        const env = {
            APPLE_CLIENT_ID: 'es.gerarai.signin',
            APPLE_TEAM_ID: 'TEAM123456',
            APPLE_KEY_ID: 'KEY1234567',
            // Como se pega en un .env: saltos escapados en una línea.
            APPLE_PRIVATE_KEY: pem.replace(/\n/g, '\\n'),
        };
        expect(configuredOAuthProviderIds(env)).toEqual(['apple']);
        const apple = buildSocialProviders(env)?.apple as { clientSecret: string };
        const [header, payload, signature] = apple.clientSecret.split('.');
        expect(JSON.parse(Buffer.from(header, 'base64url').toString()))
            .toMatchObject({ alg: 'ES256', kid: 'KEY1234567' });
        const claims = JSON.parse(Buffer.from(payload, 'base64url').toString());
        expect(claims).toMatchObject({
            iss: 'TEAM123456',
            aud: 'https://appleid.apple.com',
            sub: 'es.gerarai.signin',
        });
        expect(claims.exp - claims.iat).toBeLessThanOrEqual(15_777_000);
        expect(verify(
            'sha256',
            Buffer.from(`${header}.${payload}`),
            { key: publicKey, dsaEncoding: 'ieee-p1363' },
            Buffer.from(signature, 'base64url'),
        )).toBe(true);
        // El getter cachea: dos lecturas seguidas dan el mismo JWT.
        expect(apple.clientSecret).toBe(apple.clientSecret);
    });

    it('clave .p8 corrupta desactiva apple en lugar de romper el login', () => {
        vi.spyOn(console, 'warn').mockImplementation(() => {});
        const env = {
            APPLE_CLIENT_ID: 'es.gerarai.signin',
            APPLE_TEAM_ID: 'TEAM123456',
            APPLE_KEY_ID: 'KEY1234567',
            APPLE_PRIVATE_KEY: 'esto-no-es-una-clave',
        };
        expect(buildSocialProviders(env)).toBeUndefined();
    });

    it('appleClientSecret firma claims exactos', () => {
        const { privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
        const jwt = appleClientSecret({
            clientId: 'es.gerarai.signin',
            teamId: 'TEAM123456',
            keyId: 'KEY1234567',
            privateKey: privateKey.export({ type: 'pkcs8', format: 'pem' }).toString(),
        }, 1_700_000_000);
        const claims = JSON.parse(Buffer.from(jwt.split('.')[1], 'base64url').toString());
        expect(claims.iat).toBe(1_700_000_000);
        expect(claims.exp).toBe(1_700_000_000 + 150 * 24 * 60 * 60);
    });
});

describe('oauthProviderFromCallback', () => {
    it('acepta plantilla con params y ruta resuelta', () => {
        expect(oauthProviderFromCallback('/callback/:id', { id: 'google' })).toBe('google');
        expect(oauthProviderFromCallback('/callback/apple')).toBe('apple');
        expect(oauthProviderFromCallback('/callback/github', {})).toBe('github');
    });

    it('rechaza otras rutas y proveedores no soportados', () => {
        expect(oauthProviderFromCallback('/sign-up/email')).toBeNull();
        expect(oauthProviderFromCallback('/callback/facebook')).toBeNull();
        expect(oauthProviderFromCallback(undefined)).toBeNull();
        expect(oauthProviderFromCallback('/callback/:id', {})).toBeNull();
    });
});

describe('puerta de alta OAuth', () => {
    it('email verificado solo con true o "true"', () => {
        expect(providerEmailVerified(true)).toBe(true);
        expect(providerEmailVerified('true')).toBe(true);
        expect(providerEmailVerified(false)).toBe(false);
        expect(providerEmailVerified('false')).toBe(false);
        expect(providerEmailVerified(undefined)).toBe(false);
        expect(providerEmailVerified(1)).toBe(false);
    });

    it('nombre saneado sin saltos de línea ni control', () => {
        expect(sanitizeOAuthName('Nico\nAprobar: sí', 'nico@example.test')).toBe('Nico Aprobar: sí');
        expect(sanitizeOAuthName('', 'nico@example.test')).toBe('nico');
        expect(sanitizeOAuthName(undefined, '')).toBe('Usuario');
        expect(sanitizeOAuthName('x'.repeat(200), 'a@b.test')).toHaveLength(120);
    });
});

describe('rate limit OAuth', () => {
    it('frena arranque y callbacks por IP', () => {
        const rules = buildAuthRateLimit({
            hasDatabase: true,
            env: { NODE_ENV: 'production' },
        }).customRules;
        expect(rules?.['/sign-in/social']).toEqual({ window: 60, max: 10 });
        expect(rules?.['/callback/google']).toEqual({ window: 60, max: 20 });
        expect(rules?.['/callback/apple']).toEqual({ window: 60, max: 20 });
        expect(rules?.['/callback/github']).toEqual({ window: 60, max: 20 });
    });
});
