import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /screeners (verificado en el árbol, 3-dic-2026): la página monta a la vez
// el form de criba ad hoc (GET), el de guardar criba nueva, el de métrica
// personalizada y, por cada criba guardada, un form de edición y uno de
// borrado. Sin nombre accesible ninguno se expone como landmark «form»
// (#6627, #6634, #6636, #6638). Página server component: pin estructural por
// línea, patrón de library-collection-form.
const source = readFileSync('components/screeners/ScreenersWorkspace.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/screener.json', 'utf8'));

const lineWith = (needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('/screeners: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    // Pines contiguos (reserva del auditor 3 en #6639): el aria-label va
    // pegado a la etiqueta que abre el form y delante de su action; un
    // toContain suelto no cazaría un movimiento del atributo si alguien
    // compactara la línea (form y botón pueden acabar compartiéndola).
    it('criba ad hoc (GET)', () => {
        const lines = source.split('\n').filter((line) => line.includes('<form ') && line.includes("aria-label={t('screener.screens.adhocFormAria')}") && line.includes('method="get"'));
        expect(lines).toHaveLength(1);
    });

    it('edición de criba guardada (interpola el nombre)', () => {
        const lines = lineWith("<MutationForm aria-label={t('screener.screens.updateFormAria', { name: screen.name })} action={updateSavedScreenResult}");
        expect(lines).toHaveLength(1);
    });

    it('borrado de criba guardada (interpola el nombre)', () => {
        const lines = lineWith("<MutationForm aria-label={t('screener.screens.deleteFormAria', { name: screen.name })} action={deleteSavedScreen}");
        expect(lines).toHaveLength(1);
    });

    it('guardar criba nueva', () => {
        const lines = lineWith("<MutationForm aria-label={t('screener.screens.createFormAria')} action={createSavedScreenResult}");
        expect(lines).toHaveLength(1);
    });

    it('métrica personalizada', () => {
        const lines = lineWith("<MutationForm aria-label={t('screener.screens.metricFormAria')} action={createCustomMetricResult}");
        expect(lines).toHaveLength(1);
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
