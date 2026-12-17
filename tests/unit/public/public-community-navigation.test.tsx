import { render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));
vi.mock('next/navigation', () => ({ usePathname: () => '/' }));
vi.mock('next/headers', () => ({
    headers: async () => ({ get: () => request.locale === 'en' ? '/?lang=en' : '/' }),
    cookies: async () => ({ get: () => undefined }),
}));
vi.mock('@/lib/auth/public-session', () => ({ isPublicSignedIn: async () => false }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => false }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator(request.locale), getLocale: async () => request.locale };
});
vi.mock('@/lib/public-fonts', () => ({ publicSans: { className: 'sans' } }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { variable: 'editorial' } }));
vi.mock('@/lib/public-fonts-editorial-italic', () => ({ publicEditorialItalic: { variable: '', className: '' } }));
vi.mock('@/components/layout/BottomNav', () => ({ default: () => null }));
vi.mock('@/components/GerarAIWordmark', () => ({ GerarAIWordmark: () => null }));
vi.mock('@/components/PublicMobileNav', () => ({ default: () => null }));
vi.mock('@/components/layout/AppVersion', () => ({ AppVersion: () => null }));
vi.mock('@/components/ui/info-tip', () => ({ InfoTip: () => null }));
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => null }));
vi.mock('@/components/landing/LandingResearchPreview', () => ({ default: () => null }));

import PublicLayout from '@/app/(public)/layout';
import PublicLanding from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';
import en from '@/lib/i18n/messages/en/landing.json';

describe('descubrimiento público de Comunidad', () => {
    beforeEach(() => vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false }))));
    afterEach(() => vi.unstubAllGlobals());

    it.each([['es', '/comunidad-de-tesis'], ['en', '/comunidad-de-tesis?lang=en']] as const)('el enlace de navegación y el CTA preservan el idioma actual (%s)', async (locale, href) => {
        request.locale = locale;
        const text = locale === 'es' ? es : en;
        render(await PublicLayout({ children: await PublicLanding() }));
        const nav = screen.getByRole('navigation', { name: text.nav.ariaLabel });
        const main = screen.getByRole('main');
        expect(within(nav).getByRole('link', { name: text.nav.community })).toHaveAttribute('href', href);
        expect(within(main).getByRole('link', { name: text.whatsNew.features.community.cta })).toHaveAttribute('href', href);
    });
});
