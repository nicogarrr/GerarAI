import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { groupLetters, type LetterDoc } from '@/app/(root)/inversores/cartas/letters';
import { isNavItemActive, isNavItemExact, navHubForPathname } from '@/lib/constants';

// Frente D (pestañas muertas / cargas / vacíos): regresiones concretas de
// la auditoría en vivo, no guardas de texto genéricas.
describe('frente D: pestaña DCA activa', () => {
    it('en /propicks?tab=oportunidades se enciende Oportunidades DCA, no ProPicks', () => {
        const search = new URLSearchParams('tab=oportunidades');
        expect(isNavItemActive('/propicks', '/dca', search)).toBe(true);
        expect(isNavItemActive('/propicks', '/propicks', search)).toBe(false);
        expect(isNavItemExact('/propicks', '/dca', search)).toBe(true);
        // El acordeón abre Estrategia, el hub dueño de DCA.
        expect(navHubForPathname('/propicks', search)).toBe('/propicks/estrategias');
    });

    it('sin la pestaña DCA, /propicks sigue encendiendo ProPicks', () => {
        expect(isNavItemActive('/propicks', '/propicks', new URLSearchParams())).toBe(true);
        expect(isNavItemActive('/propicks', '/dca', new URLSearchParams('tab=radar'))).toBe(false);
        expect(navHubForPathname('/propicks')).toBe('/discover');
    });
});

const doc = (id: number, extra: Partial<LetterDoc> = {}): LetterDoc => ({
    id,
    title: 'Carta anual 2023',
    author: 'Warren Buffett',
    document_type: 'fund_letter',
    source_url: null,
    publication_date: null,
    status: 'ready',
    ...extra,
});

describe('frente D: cartas duplicadas', () => {
    it('la misma carta ingerida dos veces sale una sola, con la copia completa', () => {
        const groups = groupLetters([
            doc(1),
            doc(2, { title: 'carta anual 2023', source_url: 'https://example.com/carta.pdf' }),
            doc(3, { title: 'Carta anual 2024' }),
        ]);
        expect(groups).toHaveLength(1);
        expect(groups[0].letters.map((letter) => letter.id)).toEqual([3, 2]);
    });

    it('cartas distintas del mismo año no se fusionan', () => {
        const groups = groupLetters([
            doc(1, { title: 'Carta a los accionistas 2023' }),
            doc(2, { title: 'Carta de primavera 2023' }),
        ]);
        expect(groups[0].letters).toHaveLength(2);
    });
});

describe('frente D: gramática y barra de calendarios', () => {
    it('«1 regla de alerta activa» en singular en es y en, sin confundirla con eventos', () => {
        const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
        const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));
        expect(es.forum.hubAlertsSummaryOne).toBe('Tienes 1 regla de alerta activa. Es tu configuración, no el número de eventos abiertos en la bandeja.');
        expect(en.forum.hubAlertsSummaryOne).toBe('You have 1 active alert rule. That is your configuration, not the number of open inbox events.');
        const page = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
        expect(page).toContain('hubAlertsSummaryOne');
        // Las 50 seguidas no se pintan todas: el resto va plegado.
        expect(page).toContain('followedRest');
    });

    it('la barra de calendarios tiene pestaña de acciones corporativas', () => {
        const tabs = readFileSync('components/calendar/CalendarTabs.tsx', 'utf8');
        expect(tabs).toContain('"/corporate-actions"');
        const es = JSON.parse(readFileSync('lib/i18n/messages/es/calendar.json', 'utf8'));
        expect(es.tabs.accionesCorporativas).toBe('Acciones corporativas');
    });

    it('Investigación cambia de ámbito con esqueleto inmediato (clave por ámbito)', () => {
        const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
        expect(page).toContain('key={`${scope}-${sort}-${query}-${requestedPage}`}');
    });
});
