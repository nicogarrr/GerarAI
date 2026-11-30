import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { NEWS_PAGE_SIZE } from '@/lib/news-paging';

// La página de la ficha (async RSC con ~40 lecturas) no es montable en vitest,
// así que el reuso de las noticias del resumen queda guardado por inspección
// estructural del código real (mismo criterio que ficha-analyst-blocks-per-view).
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha: la página 1 de noticias reutiliza la lectura del resumen', () => {
    it('la lectura compartida pide al menos NEWS_PAGE_SIZE + 1 filas desde el offset 0 (para detectar «hay más»)', () => {
        const m = /key: 'overview-news', promise: getResearchNews\(null, 0, (\d+), ticker\)/.exec(page);
        expect(m).not.toBeNull();
        expect(Number(m![1])).toBeGreaterThanOrEqual(NEWS_PAGE_SIZE + 1);
    });

    it('solo la página 1 reutiliza newsPromise y la reetiqueta como ficha-news', () => {
        const start = page.indexOf('const fichaNewsPromise');
        const block = page.slice(start, page.indexOf('\n  // ', start + 10));
        expect(block).toContain("activeView === 'overview'");
        expect(block).toContain('fichaNewsPageNumber === 1');
        expect(block).toMatch(/newsPromise\.then\(\(entries\) => entries\.map\(\(entry\) => \(\{ \.\.\.entry, key: 'ficha-news' as const \}\)\)\)/);
        // Las demás páginas siguen pidiendo su propio tramo con offset.
        expect(block).toContain('getResearchNews(null, (fichaNewsPageNumber - 1) * NEWS_PAGE_SIZE, NEWS_PAGE_SIZE + 1, ticker)');
        // Fuera de la vista resumen no se pide nada.
        expect(block).toContain('Promise.resolve');
    });

    it('el consumidor sigue buscando la entrada ficha-news y recorta a NEWS_PAGE_SIZE', () => {
        expect(page).toContain("(await fichaNewsPromise).find((entry) => entry.key === 'ficha-news')");
        expect(page).toContain('fetchedNews.length > NEWS_PAGE_SIZE');
        expect(page).toContain('fetchedNews.slice(0, NEWS_PAGE_SIZE)');
    });

    it('las dos promesas se drenan para no dejar rechazos sin atender', () => {
        expect(page).toContain('drainRejection(newsPromise)');
        expect(page).toContain('drainRejection(fichaNewsPromise)');
    });
});
