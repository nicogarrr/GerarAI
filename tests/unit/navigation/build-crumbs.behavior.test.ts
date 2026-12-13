import { describe, expect, it } from 'vitest';
import { buildCrumbs } from '@/lib/nav/build-crumbs';
import { NAV_SECTIONS, flattenNavItems } from '@/lib/constants';
import navEs from '@/lib/i18n/messages/es/nav.json';

const labels = (path: string) => buildCrumbs(path).map((crumb) => crumb.labelKey ?? crumb.rawLabel);
const home = { href: '/inicio', labelKey: 'nav.items.inicio' };

describe('breadcrumb route behaviour', () => {
    it.each(['/inicio', '/', '/unknown', '/research-not-a-child', '/portfolio-copy'])('does not invent an anchor for %s', (path) => {
        expect(buildCrumbs(path)).toEqual([home]);
    });

    it.each([
        ['/research/news', ['nav.items.inicio', 'nav.research', 'nav.items.noticias']],
        // Grafo sin entrada en el catálogo (A12 en vivo: roto de forma
        // determinista, enlace quitado): sin ancla, solo Inicio.
        ['/knowledge-graph', ['nav.items.inicio']],
        ['/portfolio', ['nav.items.inicio', 'nav.items.resumen']],
        ['/portfolio/intelligence', ['nav.items.inicio', 'nav.items.inteligencia']],
        ['/calendar/resultados', ['nav.items.inicio', 'nav.items.calendario', 'nav.subroutes.resultados']],
        ['/calendar/suscripcion', ['nav.items.inicio', 'nav.items.calendario', 'nav.subroutes.suscripcion']],
        ['/screener', ['nav.items.inicio', 'nav.screener']],
        ['/discover', ['nav.items.inicio', 'nav.items.discover']],
        // Sin nivel de sección inventado.
        ['/recomendaciones', ['nav.items.inicio', 'nav.items.recomendaciones']],
        ['/settings', ['nav.items.inicio', 'shell.user.settings']],
    ])('uses declared parents and canonical labels for %s', (path, expected) => {
        expect(labels(path as string)).toEqual(expected);
    });

    it('returns to Learn without rewriting the actual concept URLs', () => {
        const list = '/inversores/conceptos';
        const detail = list + '/circulo-de-competencia';
        for (const path of [list, detail]) {
            const crumbs = buildCrumbs(path);
            expect(crumbs[1]).toEqual({ href: '/inversores/aprender', labelKey: 'nav.items.aprender' });
            expect(crumbs.map((crumb) => crumb.href)).toEqual([
                '/inicio', '/inversores/aprender', list, ...(path === detail ? [detail] : []),
            ]);
        }
        expect(buildCrumbs('/inversores/buffett')[1].href).toBe('/inversores');
    });

    it('saved-screen detail (sister URL) crumbs through its stage and destination', () => {
        // /screeners/[id] no tiene ancla de catalogo: sin el subtree de
        // Explorar acciones quedaba sin migas (solo Inicio, fila oculta).
        expect(buildCrumbs('/screeners/5')).toEqual([
            home,
            { href: '/discover', labelKey: 'nav.items.discover' },
            { href: '/screener', labelKey: 'nav.screener' },
        ]);
    });

    it('retired investor routes anchor on Inversores, never on the library', () => {
        // /inversores/canales y /videos redirigen (next.config.ts); si alguna
        // miga se pintara, su ancla es /inversores, no Biblioteca.
        for (const path of ['/inversores/canales', '/inversores/videos']) {
            const crumbs = buildCrumbs(path);
            expect(crumbs[1]).toMatchObject({ href: '/inversores', labelKey: 'nav.items.inversores' });
            expect(crumbs.some((crumb) => crumb.href === '/knowledge')).toBe(false);
        }
    });

    it('keeps ticker casing and cumulative hrefs for unknown research children', () => {
        expect(buildCrumbs('/research/BRK.B/custom-panel')).toEqual([
            home,
            { href: '/research', labelKey: 'nav.research' },
            { href: '/research/BRK.B', rawLabel: 'BRK.B' },
            { href: '/research/BRK.B/custom-panel', rawLabel: 'custom-panel' },
        ]);
    });

    it.each([
        ['warren-buffett', 'Warren Buffett'],
        ['berkshire', 'Berkshire'],
        ['ABC', 'ABC'],
        ['id-42', 'id-42'],
    ])('humanizes investor slug %s without changing identifiers', (slug, expected) => {
        expect(buildCrumbs(`/inversores/${slug}`).at(-1)).toEqual({ href: `/inversores/${slug}`, rawLabel: expected });
    });

    it('ignores empty trailing path segments', () => {
        expect(buildCrumbs('/research/ASTS/')).toEqual(buildCrumbs('/research/ASTS'));
    });

    it('makes every catalog route reachable without fake section links', () => {
        for (const item of flattenNavItems()) {
            const crumbs = buildCrumbs(item.href);
            expect(crumbs.at(-1)?.href, item.href).toBe(item.href);
            // Cada miga es una página real con
            // href; el título de sección ya no aparece como nivel sin href.
            for (const crumb of crumbs) {
                expect(crumb.href, item.href).toBeDefined();
                expect(crumb.href).toMatch(/^\//);
            }
        }
    });

    it('preserves catalog labels in crumbs, one per hub', () => {
        const resolve = (key: string) => key.replace(/^nav\./, '').split('.').reduce<unknown>((value, part) => {
            return value && typeof value === 'object' ? (value as Record<string, unknown>)[part] : undefined;
        }, navEs);
        const catalog = flattenNavItems();
        for (const hub of NAV_SECTIONS.flatMap((section) => section.items)) {
            const crumbs = buildCrumbs(hub.href);
            const texts = crumbs.map((crumb) => crumb.labelKey ? resolve(crumb.labelKey) : crumb.rawLabel);
            // La última miga es la etiqueta del catálogo del hub (para
            // /portfolio, «Resumen», no el nombre de la sección «Cartera»).
            const catalogLabel = catalog.find((item) => item.href === hub.href)?.labelKey;
            expect(catalogLabel, hub.href).toBeDefined();
            expect(texts, hub.href).toContain(resolve(catalogLabel as string));
        }
    });
});
