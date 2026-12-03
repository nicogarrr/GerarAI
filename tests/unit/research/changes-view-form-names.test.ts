import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Vista «changes» de /research/[ticker] (triaje a11y 3-dic-2026 sobre el
// árbol): ManagementCredibilitySection monta a la vez los forms de importar
// afirmaciones y reconciliar (misma fila), el form de registrar promesa y un
// form de explicación por promesa; DecisionLessonsSection monta el form de
// proponer lecciones, un form de edición por lección no aprobada y dos forms
// (aprobar/rechazar) por lección propuesta. Sin nombre accesible, un lector
// de pantalla anuncia landmarks «form» idénticos. Los estáticos reusan la
// clave del texto visible (botón o <h3>); los repetidos interpolan lo que la
// fila muestra ({promise} = <h3> de la promesa, {lesson} = texto de la
// lección), nunca ids de base de datos (regla del padre 2-dic).
const mgmt = readFileSync('components/research/sections/ManagementCredibilitySection.tsx', 'utf8');
const lessons = readFileSync('components/research/sections/DecisionLessonsSection.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

const linesWith = (source: string, needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('ManagementCredibilitySection: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('importar afirmaciones y reconciliar (coexisten en la misma fila)', () => {
        const lines = linesWith(mgmt, 'importManagementCallClaims.bind(null, ticker)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.managementSection.importClaims')}");
        const rec = linesWith(mgmt, 'reconcileManagementCredibility.bind(null, ticker)');
        expect(rec).toHaveLength(1);
        expect(rec[0]).toContain("aria-label={t('research.managementSection.reconcile')}");
        // Mismo renglón físico: los dos nombres son distintos.
        expect(lines[0]).toBe(rec[0]);
    });

    it('registrar promesa', () => {
        const lines = linesWith(mgmt, 'createManagementPromiseResult.bind(null, ticker)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.managementSection.recordTitle')}");
    });

    it('explicación por promesa (interpola la promesa visible, no el id)', () => {
        const lines = linesWith(mgmt, 'updateManagementExplanationResult.bind(null, ticker, promise.id)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain(
            "aria-label={t('research.managementSection.explanationFormAria', { promise: promise.promise })}",
        );
        expect(lines[0]).not.toContain('{ promise: promise.id }');
    });
});

describe('DecisionLessonsSection: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('proponer desde desvíos', () => {
        const lines = linesWith(lessons, 'proposeDecisionLessons.bind(null, ticker)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.lessonsSection.proposeFromDeviations')}");
    });

    it('edición por lección (interpola la lección visible)', () => {
        const lines = linesWith(lessons, 'updateDecisionLessonResult.bind(null, ticker, item.id)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain(
            "aria-label={t('research.lessonsSection.updateFormAria', { lesson: item.lesson })}",
        );
    });

    it('aprobar y rechazar por lección propuesta (mismo renglón, nombres distintos)', () => {
        const approve = linesWith(lessons, "decideDecisionLesson.bind(null, ticker, item.id, 'approve')");
        const reject = linesWith(lessons, "decideDecisionLesson.bind(null, ticker, item.id, 'reject')");
        expect(approve).toHaveLength(1);
        expect(reject).toHaveLength(1);
        expect(approve[0]).toContain(
            "aria-label={t('research.lessonsSection.approveFormAria', { lesson: item.lesson })}",
        );
        expect(reject[0]).toContain(
            "aria-label={t('research.lessonsSection.rejectFormAria', { lesson: item.lesson })}",
        );
        expect(approve[0]).toBe(reject[0]);
    });
});

describe('changes view: las claves nuevas existen en es y en con valores exactos', () => {
    it('managementSection', () => {
        expect(es.managementSection.explanationFormAria).toBe('Guardar la explicación de la promesa {promise}');
        expect(en.managementSection.explanationFormAria).toBe('Save the explanation of the promise {promise}');
    });

    it('lessonsSection', () => {
        expect(es.lessonsSection.updateFormAria).toBe('Editar la lección {lesson}');
        expect(es.lessonsSection.approveFormAria).toBe('Aprobar la lección {lesson}');
        expect(es.lessonsSection.rejectFormAria).toBe('Rechazar la lección {lesson}');
        expect(en.lessonsSection.updateFormAria).toBe('Edit the lesson {lesson}');
        expect(en.lessonsSection.approveFormAria).toBe('Approve the lesson {lesson}');
        expect(en.lessonsSection.rejectFormAria).toBe('Reject the lesson {lesson}');
    });
});
