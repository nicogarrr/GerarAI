import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// PR-E del triaje a11y 3-dic-2026: los dos forms GET de búsqueda que quedaban
// sin landmark (el filtro del índice de /research y el buscador de /search).
// LibrarySearchForm (/knowledge) ya llevaba role="search" y queda pineado
// como regresión. Patrón del repo: PortfolioTransactions y LibrarySearchForm
// (role="search" + aria-label con texto visible). Ninguna clave i18n nueva:
// se reusan research.filterLabel (etiqueta sr-only visible del campo) y
// search.title (el <h1> «Búsqueda universal»).
const research = readFileSync('app/(root)/research/page.tsx', 'utf8');
const search = readFileSync('app/(root)/search/page.tsx', 'utf8');
const library = readFileSync('components/knowledge/LibrarySearchForm.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const esSearch = JSON.parse(readFileSync('lib/i18n/messages/es/search.json', 'utf8'));

const linesWith = (source: string, needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('landmarks de búsqueda: cada form GET de búsqueda expone role="search" con nombre', () => {
    it('/research: el filtro del índice', () => {
        const lines = linesWith(research, 'action="/research"');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain('method="get"');
        expect(lines[0]).toContain('role="search"');
        expect(lines[0]).toContain("aria-label={t('research.filterLabel')}");
    });

    it('/search: el buscador universal', () => {
        const lines = linesWith(search, 'method="get"');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain('role="search"');
        expect(lines[0]).toContain("aria-label={t('search.title')}");
    });

    it('/knowledge: LibrarySearchForm conserva su role="search" (regresión)', () => {
        const lines = linesWith(library, 'method="get"');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain('role="search"');
    });
});

describe('las claves reutilizadas siguen siendo el texto visible', () => {
    it('valores exactos en es', () => {
        expect(es.filterLabel).toBe('Filtrar por ticker o nombre');
        expect(esSearch.title).toBe('Búsqueda universal');
    });
});
