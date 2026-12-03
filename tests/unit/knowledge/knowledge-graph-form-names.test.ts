import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /knowledge-graph (verificado en el árbol, 3-dic-2026): el form de
// sincronización (PageHeader, siempre visible) convive con el form de filtro
// (visible cuando no hay nodo seleccionado). Sin nombre accesible ninguno se
// expone como landmark «form» (#6627, #6634, #6636). Página server component:
// pin estructural por línea, patrón de library-collection-form.
const source = readFileSync('app/(root)/knowledge-graph/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/knowledgeGraph.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/knowledgeGraph.json', 'utf8'));

describe('/knowledge-graph: los dos formularios llevan nombre accesible', () => {
    it('el form de sincronización (PageHeader)', () => {
        const lines = source.split('\n').filter((line) => line.includes('syncKnowledgeGraph}'));
        expect(lines).toHaveLength(1);
        // Contigüedad exigida: form y botón de submit comparten línea y un
        // toContain suelto no protege un movimiento del atributo al Button
        // (mutante medido por el auditor 2 en #6638).
        expect(lines[0]).toContain("<MutationForm aria-label={t('knowledgeGraph.page.syncFormAria')}");
    });

    it('el form de filtro (vista sin nodo seleccionado)', () => {
        const lines = source.split('\n').filter((line) => line.includes('method="get"'));
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("<form aria-label={t('knowledgeGraph.page.filterFormAria')}");
    });

    it('las claves existen en es y en', () => {
        expect(es.page.syncFormAria).toBe('Sincronizar el grafo de conocimiento');
        expect(es.page.filterFormAria).toBe('Filtrar el grafo');
        expect(en.page.syncFormAria).toBe('Sync the knowledge graph');
        expect(en.page.filterFormAria).toBe('Filter the graph');
    });
});
