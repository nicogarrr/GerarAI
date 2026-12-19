import { render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => true }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator('es'), getLocale: async () => 'es', getFormat: async () => ({}) };
});
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => <div /> }));
vi.mock('@/components/landing/LandingResearchPreview', () => ({ default: () => <div /> }));
vi.mock('@/lib/public-fonts-editorial-italic', () => ({ publicEditorialItalic: { variable: '', className: '' } }));

import PublicLanding from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';

/** Elegible para el motor: escritorio >=1024px con puntero fino, sin
 *  movimiento reducido. El resto de consultas (móvil, reduced-motion) no. */
function stubMatchMedia(desktop: boolean) {
    vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
        matches: desktop && query.includes('min-width: 1024px'),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
    })));
}

describe('PublicLanding: acentos Liquid Glass', () => {
    beforeEach(() => {
        // El motor se importa en idle tras la hidratación: en la prueba el
        // idle llega de inmediato para que el ramal desktop sea observable.
        vi.stubGlobal('requestIdleCallback', (cb: () => void) => { cb(); return 1; });
        vi.stubGlobal('cancelIdleCallback', () => {});
    });
    afterEach(() => { vi.unstubAllGlobals(); });

    it('ramal desktop: el botón de alta monta el motor y la tarjeta no; los de metodología son enlaces planos subrayados', async () => {
        stubMatchMedia(true);
        render(await PublicLanding());
        // El motor se importa en idle tras la hidratación y SUSTITUYE los
        // nodos base: consultar de nuevo dentro del waitFor (referencias
        // frescas), no reutilizar las del primer render.
        await waitFor(() => expect(screen.getByRole('link', { name: es.hero.ctaStart })).toHaveAttribute('data-glass-host'));
        const signup = screen.getByRole('link', { name: es.hero.ctaStart });
        expect(signup).toHaveAttribute('href', '/sign-up');
        expect(signup).toHaveClass('bg-primary');
        const investorCard = screen.getByRole('link', { name: (name) => name.startsWith(es.hero.paths.investor.title)
                && name.includes(es.hero.paths.investor.body) && name.endsWith(es.hero.ctaStart) });
        expect(investorCard).toHaveAttribute('href', '/sign-up');
        expect(screen.getAllByRole('link').filter((link) => link.getAttribute('href') === '/sign-up')).toEqual([investorCard, signup]);
        expect(investorCard).not.toHaveAttribute('data-glass-host');
        // Los CTA secundarios son deliberadamente enlaces planos subrayados
        // (convención inline-link-underline), no GlassButton.
        const metodologia = [
            ...screen.getAllByRole('link', { name: es.hero.ctaMethodology }),
            ...screen.getAllByRole('link', { name: es.product.access.methodology }),
        ];
        expect(metodologia.length).toBeGreaterThanOrEqual(2);
        for (const link of metodologia) {
            expect(link).not.toHaveAttribute('data-glass-host');
            expect(link).toHaveAttribute('href', '/metodologia');
            expect(link.className).toContain('underline');
        }
    });

    it('ramal desktop: cada tarjeta de características es una GlassCard', async () => {
        stubMatchMedia(true);
        render(await PublicLanding());
        await waitFor(() => expect(screen.getAllByRole('link', { name: es.hero.ctaStart })[0]).toHaveAttribute('data-glass-host'));
        const titles = [
            es.product.features.research.title,
            es.product.features.portfolio.title,
            es.product.features.plan.title,
            es.product.features.alerts.title,
            es.product.features.discovery.title,
            es.product.features.library.title,
        ];
        for (const title of titles) {
            const heading = screen.getByRole('heading', { name: title });
            expect(heading.closest('[data-glass-host]')).not.toBeNull();
        }
    });

    it('escritorio: las tres etiquetas completas son texto fijo dentro de su tarjeta de cristal', async () => {
        stubMatchMedia(true);
        const { container } = render(await PublicLanding());
        const section = container.querySelector<HTMLElement>('#landing-transparency')!;
        await waitFor(() => expect(section.querySelectorAll('div[data-glass-host]')).toHaveLength(3));
        const { tagOfficial, tagEstimated, tagMissing } = es.product.transparency;
        for (const tag of [tagOfficial, tagEstimated, tagMissing]) {
            const badge = within(section).getByText(tag, { exact: true });
            expect(badge).toBeVisible();
            expect(badge).not.toHaveAttribute('aria-hidden');
            expect(badge.closest('div[data-glass-host]')).not.toBeNull();
            expect(badge).toHaveClass('max-w-full');
            expect(badge).not.toHaveClass('absolute');
        }
        expect(section.querySelector('[data-glass-marquee]')).toBeNull();
    });

    it('ramal base (móvil o sin motor): la landing queda en su diseño CSS, nunca en blanco', async () => {
        stubMatchMedia(false);
        const { container } = render(await PublicLanding());
        // Sin importación del motor: nada cambia tras el idle.
        await new Promise((resolve) => setTimeout(resolve, 20));
        const signup = screen.getByRole('link', { name: es.hero.ctaStart });
        expect(signup).toHaveAttribute('href', '/sign-up');
        expect(signup).not.toHaveAttribute('data-glass-host');
        expect(signup).toHaveClass('rounded-full');
        const investorCard = screen.getByRole('link', { name: (name) => name.startsWith(es.hero.paths.investor.title)
                && name.includes(es.hero.paths.investor.body) && name.endsWith(es.hero.ctaStart) });
        expect(investorCard).toHaveAttribute('href', '/sign-up');
        expect(screen.getAllByRole('link').filter((link) => link.getAttribute('href') === '/sign-up')).toEqual([investorCard, signup]);
        expect(investorCard).not.toHaveAttribute('data-glass-host');
        const metodologia = [
            ...screen.getAllByRole('link', { name: es.hero.ctaMethodology }),
            ...screen.getAllByRole('link', { name: es.product.access.methodology }),
        ];
        expect(metodologia.length).toBeGreaterThanOrEqual(2);
        for (const link of metodologia) {
            expect(link).toHaveAttribute('href', '/metodologia');
            expect(link).not.toHaveAttribute('data-glass-host');
        }
        // Las tres etiquetas se leen igual sin motor (span base, sin host).
        expect(container.querySelectorAll('span[data-glass-host]')).toHaveLength(0);
        for (const tag of ['Oficial', 'Estimado', 'Sin datos']) {
            expect(container.textContent).toContain(tag);
        }
    });
});
