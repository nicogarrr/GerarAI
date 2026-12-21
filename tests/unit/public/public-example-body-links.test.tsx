import { prerender } from 'react-dom/static';
import { afterEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ path: '/ejemplo', cookieLocale: 'es', signedIn: false }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-gerarai-requested-path': request.path }),
    cookies: async () => ({ get: (name: string) => name === 'gerarai_locale' ? { value: request.cookieLocale } : undefined }),
}));
vi.mock('@/lib/anonymous-session', () => ({ readSessionWhenCookies: async () => request.signedIn ? { user: { id: 'fixture' } } : null }));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: async () => null }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => false }));

import PublicExamplePage from '@/app/(public)/ejemplo/page';

afterEach(() => vi.unstubAllEnvs());

describe('enlaces del cuerpo del ejemplo público', () => {
    it.each([
        ['?lang=en', 'es', '?lang=en', false],
        ['?lang=es', 'en', '?lang=es', false],
        ['', 'es', '', false],
        ['', 'en', '?lang=en', false],
        ['?lang=en', 'es', '?lang=en', true],
    ] as const)('consulta %s, cookie %s, sufijo público %s y sesión %s', async (search, cookieLocale, suffix, signedIn) => {
        vi.stubEnv('E2E_AUTH_BYPASS', '0');
        Object.assign(request, { path: `/ejemplo${search}`, cookieLocale, signedIn });
        const { prelude } = await prerender(await PublicExamplePage());
        const html = await new Response(prelude).text();
        const doc = new DOMParser().parseFromString(html, 'text/html');
        const links = [...doc.querySelectorAll('main a[href^="/"]')].map(link => link.getAttribute('href'));
        expect(links).toEqual([
            `/${suffix}`,
            signedIn ? '/inicio' : `/sign-up${suffix}`,
            `/metodologia${suffix}`,
        ]);
    });
});
