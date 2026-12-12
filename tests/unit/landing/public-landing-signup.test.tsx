import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
const state = vi.hoisted(() => ({ open: false, locale: 'es' as 'es' | 'en' }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => state.open }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator(state.locale), getLocale: async () => state.locale };
});
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => <div /> }));
import PublicLanding, { generateMetadata } from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';
import en from '@/lib/i18n/messages/en/landing.json';
import helpEs from '@/lib/i18n/messages/es/help.json';
import helpEn from '@/lib/i18n/messages/en/help.json';

describe('PublicLanding: registro abierto o cerrado', () => {
    afterEach(() => vi.unstubAllEnvs());
    it.each([['es', false], ['es', true], ['en', false], ['en', true]] as const)('%s abierto=%s', async (locale, open) => {
        state.locale = locale; state.open = open;
        const text = locale === 'es' ? es : en;
        const view = render(await PublicLanding());
        const cta = open ? text.hero.ctaStart : text.hero.ctaAccess;
        expect(screen.getAllByRole('link', { name: cta })).toHaveLength(2);
        expect(screen.getByText(text.product.access.body)).toBeInTheDocument();
        expect(screen.getByText(text.product.access.note)).toBeInTheDocument();
        expect(view.container.textContent).not.toMatch(/aprobación manual|invitación|invite-only|manually approved|te contamos las condiciones|share the terms|cobro automático|automatic charge/i);
        for (const link of screen.getAllByRole('link', { name: cta })) expect(link).toHaveAttribute('href', '/sign-up');
        expect((await generateMetadata()).openGraph).toMatchObject({ locale: locale === 'es' ? 'es_ES' : 'en_US' });
    });
    it.each([['es', undefined], ['es', '1'], ['en', undefined], ['en', '1']] as const)(
        'el recorrido %s respeta PRICING_PAGE_ENABLED=%s', async (locale, pricingFlag) => {
            state.locale = locale;
            vi.stubEnv('PRICING_PAGE_ENABLED', pricingFlag);
            const { container } = render(await PublicLanding());
            const { tour } = locale === 'es' ? es : en;
            const nav = within(screen.getByRole('navigation', { name: tour.title }));
            expect(nav.getAllByRole('link').map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
                [tour.product, '#landing-product'],
                [tour.journey, '#landing-journey'],
                [tour.transparency, '#landing-transparency'],
                ...(pricingFlag === '1' ? [[tour.pricing, '/precios']] : []),
            ]);
            for (const id of ['landing-product', 'landing-journey', 'landing-transparency']) {
                expect(container.querySelectorAll(`section#${id} h2`)).toHaveLength(1);
            }
        },
    );
    it('el FAQ no afirma precio, invitación ni condiciones no verificadas', () => {
        expect(helpEs.faqs.item0.answer).toContain('La pantalla de acceso indica');
        expect(helpEn.faqs.item0.answer).toContain('The access page shows');
        for (const faq of [helpEs.faqs.item0, helpEn.faqs.item0]) {
            expect(faq.answer).not.toMatch(/invitación|manual|invite-only|terms|condiciones|gratis|free|cobr|charg/i);
        }
    });
});
