import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => true }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator('es'), getLocale: async () => 'es' };
});
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => <div /> }));
vi.mock('@/lib/public-fonts-editorial-italic', () => ({ publicEditorialItalic: { variable: '', className: '' } }));

import PublicLanding from '@/components/landing/PublicLanding';
import es from '@/lib/i18n/messages/es/landing.json';

describe('PublicLanding: acentos Liquid Glass', () => {
    it('los cuatro CTA son GlassButton y siguen siendo enlaces con su destino', async () => {
        render(await PublicLanding());
        const signup = screen.getAllByRole('link', { name: es.hero.ctaStart });
        expect(signup).toHaveLength(2);
        for (const link of signup) {
            expect(link).toHaveAttribute('data-glass-host');
            expect(link).toHaveAttribute('href', '/sign-up');
            expect(link.className).toContain('bg-primary');
        }
        const metodologia = [
            ...screen.getAllByRole('link', { name: es.hero.ctaMethodology }),
            ...screen.getAllByRole('link', { name: es.product.access.methodology }),
        ];
        expect(metodologia.length).toBeGreaterThanOrEqual(2);
        for (const link of metodologia) {
            expect(link).toHaveAttribute('data-glass-host');
            expect(link).toHaveAttribute('href', '/metodologia');
        }
    });

    it('cada tarjeta de características es una GlassCard', async () => {
        render(await PublicLanding());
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

    it('las tres etiquetas de transparencia son GlassBadge sobre su GlassCard', async () => {
        const { container } = render(await PublicLanding());
        const badges = container.querySelectorAll('span[data-glass-host]');
        expect(badges).toHaveLength(3);
        const texts = [...badges].map((badge) => badge.textContent ?? '');
        for (const tag of ['Oficial', 'Estimado', 'Sin datos']) {
            expect(texts.some((text) => text.includes(tag))).toBe(true);
        }
        for (const badge of badges) {
            expect(badge.closest('div[data-glass-host]')).not.toBeNull();
        }
    });
});
