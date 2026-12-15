// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ headers: async () => new Headers() }));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: async () => ({ api: {} }) }));

import { isFreshSession, OAUTH_REAUTH_MAX_AGE_MS } from '@/lib/auth/credential-account';

describe('isFreshSession (reautenticación OAuth, PAS-01)', () => {
    const now = Date.parse('2026-12-15T21:00:00Z');

    it('sesión recién creada por el proveedor es fresca', () => {
        expect(isFreshSession(new Date(now - 60_000), now)).toBe(true);
        expect(isFreshSession(new Date(now - OAUTH_REAUTH_MAX_AGE_MS), now)).toBe(true);
    });

    it('sesión vieja no sustituye a la contraseña', () => {
        expect(isFreshSession(new Date(now - OAUTH_REAUTH_MAX_AGE_MS - 1), now)).toBe(false);
        expect(isFreshSession(new Date(now - 6 * 24 * 3600_000), now)).toBe(false);
    });

    it('sin fecha, fecha inválida o futura: no es prueba', () => {
        expect(isFreshSession(undefined, now)).toBe(false);
        expect(isFreshSession(null, now)).toBe(false);
        expect(isFreshSession('no-es-fecha', now)).toBe(false);
        expect(isFreshSession(new Date(now + 60_000), now)).toBe(false);
    });
});
