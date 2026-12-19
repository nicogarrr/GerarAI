import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const state = vi.hoisted(() => ({ open: false, locale: 'es' as 'es' | 'en' }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => state.open }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator(state.locale), getLocale: async () => state.locale };
});
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => <div /> }));
vi.mock('@/components/landing/LandingResearchPreview', () => ({ default: () => <div /> }));
vi.mock('@/lib/public-fonts-editorial-italic', () => ({ publicEditorialItalic: { variable: '', className: '' } }));
import PublicLanding, { generateMetadata } from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';
import en from '@/lib/i18n/messages/en/landing.json';
import helpEs from '@/lib/i18n/messages/es/help.json';
import helpEn from '@/lib/i18n/messages/en/help.json';

describe('PublicLanding: registro abierto o cerrado', () => {
    beforeEach(() => {
        // Probar la copia con el fallback CSS, sin depender de WebGL en jsdom.
        vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false })));
    });
    afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });
    it.each([['es', false], ['es', true], ['en', false], ['en', true]] as const)('%s abierto=%s', async (locale, open) => {
        state.locale = locale; state.open = open;
        const text = locale === 'es' ? es : en;
        const view = render(await PublicLanding());
        const cta = open ? text.hero.ctaStart : text.hero.ctaAccess;
        const signup = screen.getByRole('link', { name: cta });
        const investorCard = screen.getByRole('link', { name: (name) => name.startsWith(text.hero.paths.investor.title)
                && name.includes(text.hero.paths.investor.body) && name.endsWith(cta) });
        expect(signup).toHaveAttribute('href', '/sign-up');
        expect(investorCard).toHaveAttribute('href', '/sign-up');
        expect(screen.getAllByRole('link').filter((link) => link.getAttribute('href') === '/sign-up')).toEqual([investorCard, signup]);
        // La nota de acceso vive en hero.accessNote (era product.access.note).
        expect(screen.getByText(text.hero.accessNote)).toBeInTheDocument();
        expect(screen.getByText(text.product.access.body)).toBeInTheDocument();
        // QA 15-dic-2026: la home SÍ declara las condiciones reales del alta
        // (aprobación manual por tandas), igual que /sign-up. Lo prohibido es
        // inventar condiciones: invitación, cobro automático, condiciones por
        // revelar.
        expect(view.container.textContent).not.toMatch(/invitación|invite-only|te contamos las condiciones|share the terms|cobro automático|automatic charge/i);
        expect((await generateMetadata()).openGraph).toMatchObject({ locale: locale === 'es' ? 'es_ES' : 'en_US' });
    });
    it.each(['es', 'en'] as const)('sin nav duplicada previa a la captura (%s)', async (locale) => {
        state.locale = locale;
        const { container } = render(await PublicLanding());
        expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
        for (const id of ['landing-product', 'landing-journey', 'landing-transparency']) {
            expect(container.querySelectorAll(`section#${id} h2`)).toHaveLength(1);
        }
    });
    it('el FAQ no afirma precio, invitación ni condiciones no verificadas', () => {
        expect(helpEs.faqs.item0.answer).toContain('La pantalla de acceso indica');
        expect(helpEn.faqs.item0.answer).toContain('The access page shows');
        for (const faq of [helpEs.faqs.item0, helpEn.faqs.item0]) {
            expect(faq.answer).not.toMatch(/invitación|manual|invite-only|terms|condiciones|gratis|free|cobr|charg/i);
        }
    });
});
