import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import PublicLayout from '@/app/(public)/layout';
import PublicCompanyPage from '@/app/(public)/empresa/[ticker]/page';

const request = vi.hoisted(() => ({ path: '/help', signedIn: false, signUpOpen: false }));
vi.mock('next/navigation', () => ({ usePathname: () => request.path }));
vi.mock('next/headers', () => ({ headers: async () => ({ get: () => request.path }) }));
vi.mock('@/lib/auth/public-session', () => ({ isPublicSignedIn: async () => request.signedIn }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => request.signUpOpen }));
vi.mock('@/lib/i18n/server', async () => {
    const { createFormatters } = await import('@/lib/format');
    return {
        getT: async () => (key: string) => key,
        getLocale: async () => 'es',
        getFormat: async () => createFormatters('es'),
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
