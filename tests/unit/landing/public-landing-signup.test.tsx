import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
const state = vi.hoisted(() => ({ open: false, locale: 'es' as 'es' | 'en' }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => state.open }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator(state.locale), getLocale: async () => state.locale };
});
import PublicLanding, { generateMetadata } from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';
import en from '@/lib/i18n/messages/en/landing.json';
import helpEs from '@/lib/i18n/messages/es/help.json';
import helpEn from '@/lib/i18n/messages/en/help.json';

describe('PublicLanding: registro abierto o cerrado', () => {
    it.each([['es', false], ['es', true], ['en', false], ['en', true]] as const)('%s abierto=%s', async (locale, open) => {
        state.locale = locale; state.open = open;
        const { container } = render(await PublicLanding());
        const { hero } = locale === 'es' ? es : en;
        const demo = screen.getByRole('link', { name: hero.productDemo });
        const signup = screen.getByRole('link', { name: open ? hero.ctaStart : hero.ctaAccess });
        expect(demo).toHaveAttribute('href', locale === 'es' ? '/ejemplo' : '/demo?lang=en');
        expect(demo).toHaveClass('bg-primary');
        expect(signup).toHaveAttribute('href', locale === 'es' ? '/sign-up' : '/sign-up?lang=en');
        expect(signup).not.toHaveClass('bg-primary');
        expect(screen.getByText(hero.productAccessNote)).toBeInTheDocument();
        expect(screen.getByText(hero.productDisclaimer)).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/invitación|invite-only|cobro automático|automatic charge/i);
        expect((await generateMetadata()).openGraph).toMatchObject({ locale: locale === 'es' ? 'es_ES' : 'en_US' });
    });
    it.each(['es', 'en'] as const)('la captura es visible en el hero sin selectores (%s)', async (locale) => {
        state.locale = locale;
        const { container } = render(await PublicLanding());
        const { hero } = locale === 'es' ? es : en;
        const shot = screen.getByRole('img', { name: hero.productImageAlt });
        expect(shot).toHaveAttribute('src', `/landing/app-company-${locale}-mobile.webp`);
        expect(shot.closest('picture')?.querySelector('source')).toHaveAttribute('srcset', `/landing/app-company-${locale}-desktop.webp`);
        expect(shot.closest('section')).toContainElement(screen.getByRole('heading', { level: 1 }));
        expect(shot.closest('figure')).toHaveTextContent(hero.productCaption);
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
        expect(container).not.toHaveTextContent(hero.prefs.title);
    });
    it('el FAQ no afirma precio, invitación ni condiciones no verificadas', () => {
        expect(helpEs.faqs.item0.answer).toContain('La pantalla de acceso indica');
        expect(helpEn.faqs.item0.answer).toContain('The access page shows');
        for (const faq of [helpEs.faqs.item0, helpEn.faqs.item0]) {
            expect(faq.answer).not.toMatch(/invitación|manual|invite-only|terms|condiciones|gratis|free|cobr|charg/i);
        }
    });
});
