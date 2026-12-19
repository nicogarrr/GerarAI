import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import PublicLayout from '@/app/(public)/layout';
import PublicCompanyPage from '@/app/(public)/empresa/[ticker]/page';

const request = vi.hoisted(() => ({ path: '/help', signedIn: false, signUpOpen: false, locale: 'es' as 'es' | 'en' }));
vi.mock('next/navigation', () => ({ usePathname: () => request.path }));
vi.mock('next/headers', () => ({ headers: async () => ({ get: () => request.path }) }));
vi.mock('@/lib/auth/public-session', () => ({ isPublicSignedIn: async () => request.signedIn }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => request.signUpOpen }));
vi.mock('@/lib/i18n/server', async () => {
    const { createFormatters } = await import('@/lib/format');
    return {
        getT: async () => (key: string) => key,
        getLocale: async () => request.locale,
        getFormat: async () => createFormatters(request.locale),
    };
});
vi.mock('@/lib/public-fonts', () => ({ publicSans: { className: 'sans' } }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { variable: 'editorial' } }));
vi.mock('@/components/layout/BottomNav', () => ({ default: () => <nav aria-label="App" /> }));
vi.mock('@/components/GerarAIWordmark', () => ({ GerarAIWordmark: () => null }));
vi.mock('@/components/PublicMobileNav', () => ({ default: () => null }));
vi.mock('@/components/layout/AppVersion', () => ({ AppVersion: () => null }));
vi.mock('@/components/ui/info-tip', () => ({ InfoTip: () => null }));

describe('navegación pública con el layout y el shell montados juntos', () => {
    it.each([
        ['en', '?lang=en', '?lang=en', false],
        ['es', '?lang=es', '?lang=es', false],
        ['es', '', '', false],
        ['en', '?lang=en', '?lang=en', true],
    ] as const)('la ficha propaga el idioma público (%s, query %s)', async (locale, search, suffix, signedIn) => {
        Object.assign(request, { path: `/empresa/MSFT${search}`, locale, signedIn, signUpOpen: false });
        try {
            const page = await PublicCompanyPage({ params: Promise.resolve({ ticker: 'MSFT' }) });
            render(await PublicLayout({ children: page }));
            const links = within(screen.getByRole('article')).getAllByRole('link').map((item) => item.getAttribute('href'));
            for (const path of ['/ejemplo', '/metodologia', '/empresa/UBER', '/empresa/ASTS', '/empresa/NVDA', '/empresa/BN']) {
                expect(links).toContain(`${path}${suffix}`);
            }
            if (signedIn) {
                expect(links.filter(href => href?.startsWith('/inicio'))).toEqual(['/inicio']);
            } else {
                expect(links).toContain(`/sign-up${suffix}`);
                expect(links).toContain(`/sign-in${suffix}`);
            }
        } finally {
            request.locale = 'es';
        }
    });
    it.each([
        ['/help', true, 1],
        ['/help', false, 0],
        ['/estado', true, 1],
        ['/estado', false, 0],
        ['/metodologia', true, 0],
    ] as const)('%s · sesión %s: %i barras de la app', async (path, signedIn, count) => {
        Object.assign(request, { path, signedIn });
        render(await PublicLayout({ children: <main id="content">Contenido</main> }));
        expect(screen.queryAllByRole('navigation', { name: 'App' })).toHaveLength(count);
    });

    it.each([
        [true, false, '/inicio', 'landing.header.dashboard'],
        [true, true, '/inicio', 'landing.header.dashboard'],
        [false, false, '/sign-up', 'landing.hero.ctaAccess'],
        [false, true, '/sign-up', 'landing.hero.ctaStart'],
    ] as const)('ficha pública · sesión %s, alta abierta %s', async (signedIn, signUpOpen, href, label) => {
        Object.assign(request, { path: '/empresa/MSFT', signedIn, signUpOpen });
        const page = await PublicCompanyPage({ params: Promise.resolve({ ticker: 'MSFT' }) });
        render(await PublicLayout({ children: page }));
        const article = within(screen.getByRole('article'));
        expect(article.getByRole('link', { name: label })).toHaveAttribute('href', href);
        expect(Boolean(article.queryByRole('link', { name: 'landing.header.signIn' }))).toBe(!signedIn);
        if (signedIn) {
            expect(article.getAllByRole('link').map(link => link.getAttribute('href'))).not.toContain('/sign-up');
        }
    });
});
