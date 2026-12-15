import { describe, expect, it } from 'vitest';

import robots from '../../../app/robots';
import sitemap from '../../../app/sitemap';
import { requiresSession } from '@/lib/auth/session-gate';
import { siteUrl } from '@/lib/config/site';
import {
    findPublicCompany,
    PUBLIC_COMPANIES,
    publicCompanyPath,
} from '@/lib/public/public-companies';
import { publicPageMetadata, showPublicFooterDisclaimer } from '@/lib/public/public-pages';
import { isKnownRoute } from '@/lib/routing/known-routes';

/**
 * Fichas públicas de empresa: subconjunto curado indexable sin sesión.
 * Lo que se protege aquí es el corte: la ficha pública se anuncia y se
 * rastrea; la ficha completa (/research, /stocks) sigue privada y un
 * ticker no curado no se convierte en página pública.
 */
describe('fichas públicas de empresa (/empresa/[ticker])', () => {
    it('el subconjunto curado es cerrado y con rutas canónicas en mayúsculas', () => {
        expect(PUBLIC_COMPANIES.map((company) => company.ticker)).toEqual([
            'MSFT',
            'UBER',
            'ASTS',
            'NVDA',
            'BN',
        ]);
        for (const company of PUBLIC_COMPANIES) {
            expect(publicCompanyPath(company.ticker)).toBe(`/empresa/${company.ticker}`);
            expect(findPublicCompany(company.ticker.toLowerCase())?.ticker).toBe(company.ticker);
        }
        expect(findPublicCompany('ZZZZ')).toBeNull();
        // Solo MSFT tiene hoy ejemplo público con datos y fuente enlazable.
        expect(PUBLIC_COMPANIES.filter((company) => company.hasPublicExample).map((c) => c.ticker))
            .toEqual(['MSFT']);
    });

    it('no exigen sesión y la ficha completa sigue protegida', () => {
        for (const company of PUBLIC_COMPANIES) {
            const path = publicCompanyPath(company.ticker);
            expect(isKnownRoute(path), path).toBe(true);
            expect(requiresSession(path), path).toBe(false);
            expect(requiresSession(`/research/${company.ticker}`)).toBe(true);
            expect(requiresSession(`/stocks/${company.ticker}`)).toBe(true);
        }
    });

    it('el sitemap anuncia cada ficha y ninguna ruta autenticada', () => {
        const urls = sitemap().map((entry) => entry.url.replace(siteUrl(), ''));
        for (const company of PUBLIC_COMPANIES) {
            expect(urls).toContain(publicCompanyPath(company.ticker));
        }
        expect(urls.some((url) => url.startsWith('/research'))).toBe(false);
        expect(urls.some((url) => url.startsWith('/stocks'))).toBe(false);
    });

    it('robots permite /empresa y sigue bloqueando /research y /stocks', () => {
        const rules = robots().rules;
        const rule = Array.isArray(rules) ? rules[0] : rules;
        expect(rule?.allow).toContain('/empresa');
        expect(rule?.disallow).toContain('/research');
        expect(rule?.disallow).toContain('/stocks');
    });

    it('la tarjeta social y el canónico son los de la ficha, indexable', () => {
        const meta = publicPageMetadata({
            title: 'Microsoft Corporation (MSFT): ventaja competitiva y valoración',
            description: 'Ficha pública de Microsoft Corporation (MSFT) en GerarAI.',
            path: publicCompanyPath('MSFT'),
            locale: 'es',
        });
        expect(meta.alternates?.canonical).toBe('/empresa/MSFT');
        expect(meta.robots).toEqual({ index: true, follow: true });
        const og = meta.openGraph as { url?: string; title?: string };
        expect(og.url).toBe('/empresa/MSFT');
        expect(og.title).toContain('MSFT');
    });

    it('el aviso legal va en la ficha y no se repite en el pie', () => {
        expect(showPublicFooterDisclaimer('/empresa/MSFT')).toBe(false);
        expect(showPublicFooterDisclaimer('/metodologia')).toBe(true);
    });
});
