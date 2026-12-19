import { prerender } from 'react-dom/static';
import { describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ path: '/comunidad-de-tesis', cookieLocale: 'es', signedIn: false }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-gerarai-requested-path': request.path }),
    cookies: async () => ({ get: (name: string) => name === 'gerarai_locale' ? { value: request.cookieLocale } : undefined }),
}));
vi.mock('@/lib/anonymous-session', () => ({ readSessionWhenCookies: async () => request.signedIn ? { user: { id: 'test' } } : null }));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: async () => null }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => false }));
vi.mock('@/lib/public/community-summary', () => ({ getCommunityPublicSummary: async () => null }));

import PublicCommunityPage from '@/app/(public)/comunidad-de-tesis/page';

describe('enlaces del cuerpo de la puerta pública de Comunidad', () => {
    it.each([
        ['?lang=en', 'es', '?lang=en', false],
        ['?lang=es', 'en', '?lang=es', false],
        ['', 'es', '', false],
        ['?lang=en', 'es', '?lang=en', true],
    ] as const)('consulta %s, cookie %s, sufijo público %s y sesión %s', async (search, cookieLocale, suffix, signedIn) => {
        Object.assign(request, { path: `/comunidad-de-tesis${search}`, cookieLocale, signedIn });
        const { prelude } = await prerender(await PublicCommunityPage());
        const html = await new Response(prelude).text();
        expect(html).toContain(`href="/metodologia${suffix}"`);
        if (signedIn) {
            expect(html).toContain('href="/comunidad"');
            expect(html).not.toContain('href="/comunidad?');
            expect(html).not.toContain('href="/sign-up');
        } else {
            expect(html).toContain(`href="/sign-up${suffix}"`);
            expect(html).not.toContain('href="/comunidad"');
        }
    });
});
