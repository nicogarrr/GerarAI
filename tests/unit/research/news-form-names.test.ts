import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /research/news (triaje a11y 3-dic-2026 sobre el árbol): dentro del
// <details> «Añadir noticias» conviven dos MutationForm siempre montados
// (analizar un artículo e importar noticias en lote). Sin nombre accesible,
// un lector de pantalla anuncia dos forms idénticos. Cada form vive en una
// <section> con <h2> visible; el aria-label repite ese texto visible
// (patrón de #6627 y siguientes). La página es server component: pin
// estructural por línea.
const source = readFileSync('app/(root)/research/news/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

const lineWith = (needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('/research/news: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('el form de analizar un artículo', () => {
        const lines = lineWith('action={submitAnalyzeNews}');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.analyzeFormAria')}");
        expect(lines[0].indexOf('aria-label')).toBeLessThan(lines[0].indexOf('action={submitAnalyzeNews}'));
    });

    it('el form de importar noticias en lote', () => {
        const lines = lineWith('action={submitIngestFeed}');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.ingestFormAria')}");
        expect(lines[0].indexOf('aria-label')).toBeLessThan(lines[0].indexOf('action={submitIngestFeed}'));
    });
});

describe('/research/news: las claves de nombre accesible existen en es y en', () => {
    it('valores exactos (mismo texto que el <h2> visible de cada sección)', () => {
        expect(es.analyzeFormAria).toBe('Analizar un artículo');
        expect(es.ingestFormAria).toBe('Importar noticias en lote');
        expect(es.analyzeFormAria).toBe(es.analyzeTitle);
        expect(es.ingestFormAria).toBe(es.ingestTitle);
        expect(en.analyzeFormAria).toBe('Analyze an article');
        expect(en.ingestFormAria).toBe('Import news in bulk');
        expect(en.analyzeFormAria).toBe(en.analyzeTitle);
        expect(en.ingestFormAria).toBe(en.ingestTitle);
    });
});
