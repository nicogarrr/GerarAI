import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import RootError from '@/app/(root)/error';
import { CompanyNavigation } from '@/components/research/CompanyNavigation';
import { GuideContextPanel } from '@/components/research/GuideContextPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import esUi from '@/lib/i18n/messages/es/ui.json';
import enUi from '@/lib/i18n/messages/en/ui.json';
import es from '@/lib/i18n/messages/es/research.json';
import en from '@/lib/i18n/messages/en/research.json';

const context = { open_reviews: [], latest_news: [], missing_data: ['precio'] } as never;

beforeEach(() => {
    window.matchMedia = vi.fn().mockImplementation(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});

describe('Pestañas de la ficha, guía y pantalla de error en inglés', () => {
    it('mismas claves en los dos idiomas', () => {
        expect(Object.keys(enUi.rootError).sort()).toEqual(Object.keys(esUi.rootError).sort());
        expect(Object.keys(en.guideContext).sort()).toEqual(Object.keys(es.guideContext).sort());
        expect(Object.keys(en.companyNav)).toEqual(Object.keys(es.companyNav));
        expect(Object.keys(en.tabs)).toEqual(Object.keys(es.tabs));
    });

    it.each([
        ['en', 'Company sections', ['Overview', 'Valuation & financials', 'Data & sources']],
        ['es', 'Secciones de la empresa', ['Resumen', 'Valoración y finanzas', 'Datos y fuentes']],
    ] as const)('tres pestañas localizadas y destinos canónicos en %s', (locale, aria, names) => {
        render(<CompanyNavigation activeView="financials" locale={locale} ticker="MSFT" />);
        const nav = screen.getByRole('navigation', { name: aria });
        const links = within(nav).getAllByRole('link');
        expect(links.map((link) => link.textContent)).toEqual(names);
        expect(links.map((link) => link.getAttribute('href'))).toEqual([
            '/research/MSFT', '/research/MSFT?view=valoracion', '/research/MSFT?view=fuentes',
        ]);
        expect(links.filter((link) => link.getAttribute('aria-current') === 'page')).toEqual([links[1]]);
        expect(nav).toHaveClass('flex-wrap');
        expect(nav).not.toHaveClass('overflow-x-auto');
        for (const link of links) expect(link).toHaveClass('min-h-[44px]');
    });

    it('guía de investigación en inglés', () => {
        render(<LocaleProvider locale="en"><GuideContextPanel context={context} ticker="MSFT" /></LocaleProvider>);
        expect(screen.getByText('Research guide')).toBeTruthy();
        expect(screen.getByText('No open reviews.')).toBeTruthy();
        expect(screen.getByText('No news data.')).toBeTruthy();
        expect(screen.getByText('Data missing from the context')).toBeTruthy();
    });

    it('pantalla de error en inglés', () => {
        vi.spyOn(console, 'error').mockImplementation(() => {});
        render(<LocaleProvider locale="en"><RootError error={Object.assign(new Error('fetch failed'), { digest: 'abc' })} reset={vi.fn()} /></LocaleProvider>);
        expect(screen.getByRole('heading', { name: "The operation couldn't be completed" })).toBeTruthy();
        expect(screen.getByText(/^The data engine isn't available right now/)).toBeTruthy();
        expect(screen.getByText('Reference: abc')).toBeTruthy();
        expect(screen.getByRole('button', { name: 'Retry' })).toBeTruthy();
    });

    it('pantalla de error en español', () => {
        vi.spyOn(console, 'error').mockImplementation(() => {});
        render(<RootError error={new Error('boom')} reset={vi.fn()} />);
        expect(screen.getByRole('heading', { name: 'No se pudo completar la operación' })).toBeTruthy();
        expect(screen.getByText('Se produjo un error inesperado. Inténtalo de nuevo.')).toBeTruthy();
    });
});
