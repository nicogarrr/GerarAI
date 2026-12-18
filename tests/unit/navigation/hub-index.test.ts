import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { NAV_SECTIONS, sectionForRoute } from '@/lib/constants';
import propicksEn from '@/lib/i18n/messages/en/propicks.json';
import propicksEs from '@/lib/i18n/messages/es/propicks.json';

// Frente navegación 2 (2026-12-14): los seis hubs con hijos (Cartera,
// Explorar, Mercados, Investigación, Estrategia y Comunidad) enlazan a
// todos sus hijos del lateral desde su propia página (HubChildren lee
// NAV_SECTIONS, la única fuente; Cartera y Mercados en fila compacta por
// ser páginas de trabajo); Inicio no tiene hijos. Biblioteca vive en el
// lateral como hija de Investigación; y el error de Estrategia no enseña
// la nota interna de cobertura y ofrece reintento.
const HUB_PAGES = [
    ['/portfolio', 'app/(root)/portfolio/page.tsx'],
    ['/discover', 'app/(root)/discover/page.tsx'],
    ['/mercados', 'app/(root)/mercados/page.tsx'],
    ['/research', 'app/(root)/research/page.tsx'],
    ['/propicks/estrategias', 'app/(root)/propicks/estrategias/page.tsx'],
] as const;

function childrenOf(hubHref: string): string[] {
    const hub = NAV_SECTIONS.flatMap((section) => section.items).find(
        (item) => item.href === hubHref,
    );
    return (hub?.children ?? []).map((child) => child.href);
}

describe('índice de hubs', () => {
    it('cada hub enlaza exactamente a sus hijos del lateral', () => {
        expect(childrenOf('/inicio')).toEqual([]);
        expect(childrenOf('/portfolio')).toEqual([
            '/portfolio/intelligence', '/risk', '/taxes', '/calendar',
            '/corporate-actions', '/portfolio/stress', '/portfolio/what-if',
            '/portfolio/laboratorio', '/alerts',
        ]);
        expect(childrenOf('/mercados')).toEqual(['/hoy', '/resumenes', '/macro-calendar', '/cripto']);
        expect(childrenOf('/discover')).toEqual([
            '/screener', '/propicks', '/insider', '/watchlist',
            '/ownership', '/temas', '/cuellos',
        ]);
        expect(childrenOf('/research')).toEqual([
            '/research/news', '/recomendaciones', '/track-record', '/knowledge',
        ]);
        expect(childrenOf('/comunidad')).toEqual([
            '/inversores', '/inversores/cartas', '/inversores/aprender',
        ]);
        expect(childrenOf('/propicks/estrategias')).toEqual(['/plan', '/dca']);
    });

    it('las páginas de hub pintan HubChildren, salvo Comunidad', () => {
        // Comunidad: la fila de hijos duplicaba el acordeón del
        // lateral sobre el contenido (P1 re-test); fuera la subnav.
        const comunidad = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
        expect(comunidad).not.toContain('HubChildren');
        for (const [hubHref, page] of HUB_PAGES) {
            const source = readFileSync(page, 'utf8');
            expect(source, page).toContain(`<HubChildren hubHref="${hubHref}"`);
        }
        const component = readFileSync('components/layout/HubChildren.tsx', 'utf8');
        expect(component).toContain('NAV_SECTIONS');
    });

    it('ningún hub pinta tarjetas extra de otro hub (duplicado)', () => {
        // Cripto y Calendario macro son hijos de Mercados: salían también
        // como tarjetas en Explorar, duplicando índice, acordeón y buscador.
        const discover = readFileSync('app/(root)/discover/page.tsx', 'utf8');
        expect(discover).not.toContain('extraHrefs');
        expect(readFileSync('components/layout/HubChildren.tsx', 'utf8')).not.toContain('extraHrefs');
    });

    it('Biblioteca está en el lateral y su hub es Investigación', () => {
        expect(childrenOf('/research')).toContain('/knowledge');
        expect(sectionForRoute('/knowledge')).toBe('/research');
    });

    it('Estrategia: error sin nota interna y con reintento', () => {
        const source = readFileSync('app/(root)/propicks/estrategias/page.tsx', 'utf8');
        expect(source).not.toContain('dataCaveat');
        expect(source).toContain('DegradedState');
        expect(source).toContain("retryLabel={t('common.actions.retry')}");
        expect('dataCaveat' in propicksEs.audit).toBe(false);
        expect('dataCaveat' in propicksEn.audit).toBe(false);
    });
});
