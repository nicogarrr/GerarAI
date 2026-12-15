import { createTranslator } from '@/lib/i18n/translate';
import { describe, expect, it } from 'vitest';
import { brainCompanyViewHref, brainPageContext, brainPageView } from '@/lib/brain/page-context';
import { TABS, tabHref } from '@/lib/research/research-views';

const pageContext = (path: string, locale: 'es' | 'en' = 'es') => brainPageContext(path, createTranslator(locale));

const project = (href: string) => {
    const { pathname, searchParams } = new URL(href, 'https://gerarai.test');
    return brainPageView(pageContext(pathname), searchParams);
};

describe('typed Brain page view (not permissions or page data)', () => {
    it.each(TABS)('passes the canonical company tab $key', ({ key }) => {
        expect(brainCompanyViewHref('BRK.B', key)).toBe(tabHref('BRK.B', key));
        expect(project(tabHref('BRK.B', key))).toEqual({ kind: 'company', tab: key });
    });

    it.each([
        ['/research/AAPL?section=tesis-actual', 'tesis'],
        ['/research/AAPL?view=valoracion&section=financieros', 'finanzas'],
        ['/research/AAPL?view=fuentes&section=cambios', 'seguimiento'],
    ] as const)('keeps the migrated focus on %s and links to its section', (url, tab) => {
        expect(project(url)).toEqual({ kind: 'company', tab });
        const href = brainCompanyViewHref('AAPL', tab);
        expect(href).toBe(url);
        expect(project(href)).toEqual({ kind: 'company', tab });
    });

    it('does not use unknown, mismatched, or duplicate section controls', () => {
        for (const query of ['section=elsewhere', 'section=cambios', 'section=tesis-actual&section=cambios']) {
            expect(project(`/research/AAPL?${query}`)).toEqual({ kind: 'company', tab: 'resumen' });
        }
    });

    it('does not attach company view to static routes, aliases/subroutes, or ambiguous duplicate views', () => {
        for (const href of ['/research/moat-ranking?view=finanzas', '/research/news', '/research/brk.b', '/research/AAPL?view=financials', '/research/AAPL?view=constructor', '/research/AAPL/filings', '/stocks/AAPL', '/research/AAPL?view=tesis&view=finanzas']) {
            expect(project(href), href).toBeUndefined();
        }
        expect(pageContext('/screener/fosos')).toEqual({ path: '/screener/fosos', label: 'Ranking de foso', ticker: null });
        expect(pageContext('/research/moat-ranking')?.label).toBe('Ranking de foso');
        expect(pageContext('/research/moat-ranking', 'en')?.label).toBe('Moat ranking');
    });

    it('sends only the supported portfolio screens and bounded intelligence window', () => {
        expect(project('/portfolio')).toEqual({ kind: 'portfolio', tab: 'resumen' });
        expect(project('/portfolio?tab=resumen')).toEqual({ kind: 'portfolio', tab: 'resumen' });
        for (const href of ['/portfolio?tab=movimientos&ticker=AAPL', '/portfolio?tab=resumen&tab=dividendos', '/portfolio/stress', '/portfolio/what-if', '/portfolio/intelligence?years=3.5', '/portfolio/intelligence?years=3&years=5']) {
            expect(project(href), href).toBeUndefined();
        }
        expect(project('/risk?ticker=AAPL')).toEqual({ kind: 'portfolio', tab: 'riesgo' });
        expect(project('/portfolio/intelligence')).toEqual({ kind: 'portfolio', tab: 'inteligencia', years: 5 });
        expect(project('/portfolio/intelligence?years=7&atribucion=todas')).toEqual({ kind: 'portfolio', tab: 'inteligencia', years: 7 });
        expect(project('/portfolio/intelligence?years=99999')).toEqual({ kind: 'portfolio', tab: 'inteligencia', years: 20 });
    });

    it('never sends arbitrary URL params, metrics, or browser content', () => {
        expect(project('/research/AAPL?view=finanzas&years=4&periodicity=quarterly&metrics=revenue&private_note=example')).toEqual({ kind: 'company', tab: 'finanzas' });
    });
});
