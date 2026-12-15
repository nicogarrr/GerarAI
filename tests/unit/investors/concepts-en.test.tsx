import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ locale: 'en' }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ notFound: () => { throw Error('NOT_FOUND'); }, usePathname: () => '/inversores/conceptos' }));
vi.mock('next/link', () => ({
    default: ({ children, prefetch, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { prefetch?: boolean }) => (
        <a {...props} data-prefetch={String(prefetch)}>{children}</a>
    ),
}));

import ConceptsPage from '@/app/(root)/inversores/conceptos/page';
import ConceptPage from '@/app/(root)/inversores/conceptos/[slug]/page';
import { OptionPayoff } from '@/app/(root)/inversores/conceptos/OptionPayoff';
import { InvestorConcepts } from '@/app/(root)/inversores/_components/InvestorConcepts';
import { CONCEPTS } from '@/app/(root)/inversores/conceptos/concepts';
import { BEGINNER_CONCEPT_SLUGS, conceptsFor } from '@/app/(root)/inversores/conceptos/concepts-i18n';
import { LocaleProvider } from '@/lib/i18n/client';

const withLocale = (ui: React.ReactNode) => render(<LocaleProvider locale={mocks.locale as 'es' | 'en'}>{ui}</LocaleProvider>);

describe('Conceptos de inversión en inglés', () => {
    it('cada concepto tiene su versión inglesa y el español no cambia', () => {
        const en = conceptsFor('en');
        const esBySlug = new Map(CONCEPTS.map((concept) => [concept.slug, concept]));
        expect(en).toHaveLength(CONCEPTS.length);
        en.forEach((concept) => {
            const es = esBySlug.get(concept.slug);
            expect(es).toBeTruthy();
            expect(concept.source.url).toBe(es?.source.url);
            for (const field of ['summary', 'body', 'application', 'risk'] as const) expect(concept[field]).not.toBe(es?.[field]);
        });
        // Mismo conjunto en español, en orden de lectura (rampa principiante).
        expect(new Set(conceptsFor('es').map((concept) => concept.slug)))
            .toEqual(new Set(CONCEPTS.map((concept) => concept.slug)));
    });

    it('la rampa principiante abre la lista en ambos idiomas', () => {
        for (const locale of ['es', 'en'] as const) {
            expect(conceptsFor(locale).slice(0, BEGINNER_CONCEPT_SLUGS.length).map((concept) => concept.slug))
                .toEqual([...BEGINNER_CONCEPT_SLUGS]);
        }
        // Opciones/WACC/CFROI exigen base: nunca entre los seis de Aprender.
        const firstSix = conceptsFor('es').slice(0, 6).map((concept) => concept.slug);
        for (const slug of ['opciones', 'wacc', 'cfroi']) expect(firstSix).not.toContain(slug);
    });

    it('la lista de conceptos sale en inglés', async () => {
        mocks.locale = 'en';
        withLocale(await ConceptsPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getByRole('heading', { level: 1, name: 'Concepts' })).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Circle of competence' })).toBeTruthy();
        expect(screen.getAllByText('Berkshire Hathaway · 1996 letter').length).toBeGreaterThan(0);
    });

    it.each([['en', 'Learn'], ['es', 'Aprender']])('muestra la vuelta a Aprender en móvil (%s)', async (locale, title) => {
        mocks.locale = locale;
        withLocale(await ConceptsPage({ searchParams: Promise.resolve({}) }));
        const back = screen.getByRole('link', { name: title });
        expect(back).toHaveAttribute('href', '/inversores/aprender');
        expect(back).toHaveClass('min-h-11', 'md:hidden');
        expect(back).toHaveAttribute('data-prefetch', 'false');
    });

    it.each(['mouseEnter', 'focus', 'touchStart'] as const)('solo precarga la ficha elegida con %s', async (event) => {
        mocks.locale = 'en';
        withLocale(await ConceptsPage({ searchParams: Promise.resolve({}) }));
        const cards = screen.getAllByRole('link').filter((link) =>
            link.getAttribute('href')?.startsWith('/inversores/conceptos/'),
        );
        expect(cards).toHaveLength(12);
        for (const card of cards) expect(card).toHaveAttribute('data-prefetch', 'false');
        fireEvent[event](cards[1]);
        expect(cards.filter((card) => card.dataset.prefetch === 'true')).toEqual([cards[1]]);
    });

    it('la ficha de un concepto y el gráfico de opciones salen en inglés', async () => {
        mocks.locale = 'en';
        // El gráfico es un componente servidor asíncrono: se pinta aparte.
        withLocale(await ConceptPage({ params: Promise.resolve({ slug: 'wacc' }) }));
        expect(screen.getByRole('heading', { level: 1, name: 'WACC (weighted average cost of capital)' })).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'How to apply it' })).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Risk' })).toBeTruthy();
        expect(screen.getByText(/^Editorial summary/)).toBeTruthy();
        withLocale(await OptionPayoff());
        expect(screen.getByRole('region', { name: 'Interactive hypothetical options example' })).toBeTruthy();
        expect(screen.getAllByText('Long call').length).toBeGreaterThan(0);
        expect(screen.getByText('Underlying price')).toBeTruthy();
    });

    it('los conceptos de la ficha del inversor salen en inglés; en español no cambian', async () => {
        mocks.locale = 'en';
        const en = withLocale(await InvestorConcepts({ slug: 'buffett' }));
        expect(screen.getByRole('heading', { name: 'Concepts' })).toBeTruthy();
        expect(screen.getByText('See all')).toBeTruthy();
        expect(screen.getByText('Economic moat')).toBeTruthy();
        en.unmount();
        mocks.locale = 'es';
        withLocale(await InvestorConcepts({ slug: 'munger' }));
        expect(screen.getByText('Sin conceptos documentados para este inversor')).toBeTruthy();
    });
});
