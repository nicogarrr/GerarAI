import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /screeners (verificado en el árbol, 3-dic-2026): la página monta a la vez
// el form de criba ad hoc (GET), el de guardar criba nueva, el de métrica
// personalizada y, por cada criba guardada, un form de edición y uno de
// borrado. Sin nombre accesible ninguno se expone como landmark «form»
// (#6627, #6634, #6636, #6638). Página server component: pin estructural por
// línea, patrón de library-collection-form.
const source = readFileSync('app/(root)/screeners/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/screener.json', 'utf8'));

const lineWith = (needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('/screeners: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('criba ad hoc (GET)', () => {
        const lines = lineWith('method="get">');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('screener.screens.adhocFormAria')}");
    });

    it('edición de criba guardada (interpola el nombre)', () => {
        const lines = lineWith('updateSavedScreenResult');
        expect(lines.some((line) => line.includes("aria-label={t('screener.screens.updateFormAria', { name: screen.name })}"))).toBe(true);
    });

    it('borrado de criba guardada (interpola el nombre)', () => {
        const lines = lineWith('deleteSavedScreen');
        expect(lines.some((line) => line.includes("aria-label={t('screener.screens.deleteFormAria', { name: screen.name })}"))).toBe(true);
    });

    it('guardar criba nueva', () => {
        const lines = lineWith('createSavedScreenResult');
        expect(lines.some((line) => line.includes("aria-label={t('screener.screens.createFormAria')}"))).toBe(true);
    });

    it('métrica personalizada', () => {
        const lines = lineWith('createCustomMetricResult');
        expect(lines.some((line) => line.includes("aria-label={t('screener.screens.metricFormAria')}"))).toBe(true);
    });
});

describe('/screeners: las claves de nombre accesible existen en es y en', () => {
    it('valores exactos', () => {
        expect(es.screens.adhocFormAria).toBe('Ejecutar una criba ad hoc');
        expect(es.screens.updateFormAria).toBe('Editar la criba {name}');
        expect(es.screens.deleteFormAria).toBe('Borrar la criba {name}');
        expect(es.screens.createFormAria).toBe('Guardar una criba nueva');
        expect(es.screens.metricFormAria).toBe('Crear una métrica personalizada');
        expect(en.screens.adhocFormAria).toBe('Run an ad hoc screen');
        expect(en.screens.updateFormAria).toBe('Edit the screen {name}');
        expect(en.screens.deleteFormAria).toBe('Delete the screen {name}');
        expect(en.screens.createFormAria).toBe('Save a new screen');
        expect(en.screens.metricFormAria).toBe('Create a custom metric');
    });
});
