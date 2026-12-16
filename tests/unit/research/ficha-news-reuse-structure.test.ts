import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha: Novedades en Resumen y archivo solo en Fuentes', () => {
    it('no inicia una segunda lectura de noticias en Resumen', () => {
        expect(page).not.toContain('overview-news');
        const start = page.indexOf('const fichaNewsPromise');
        const block = page.slice(start, page.indexOf('\n  // ', start + 10));
        expect(block).toContain("activeView === 'documents'");
        expect(block).not.toContain("activeView === 'overview'");
        expect(block).toContain('getResearchNews(null, (fichaNewsPageNumber - 1) * NEWS_PAGE_SIZE, NEWS_PAGE_SIZE + 1, ticker, [], true)');
        expect(page).toContain("activeView === 'overview' ? <CompanyNovelties");
    });

    it('conserva el archivo, la paginación y el manejo de fallos', () => {
        expect(page).toContain("optionalSection('noticias', t('research.fichaSecNoticias'), buildNoticiasSection)");
        expect(page).toContain("(await fichaNewsPromise).find((entry) => entry.key === 'ficha-news')");
        expect(page).toContain('fetchedNews.length > NEWS_PAGE_SIZE');
        expect(page).toContain('fetchedNews.slice(0, NEWS_PAGE_SIZE)');
        expect(page).toContain('drainRejection(fichaNewsPromise)');
    });
});
