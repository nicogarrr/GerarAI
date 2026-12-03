import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /knowledge (auditoría a11y 3-dic-2026, triaje sobre el árbol): en la
// pestaña Biblioteca conviven el buscador (role=search), el form de ticker
// del documento y un form «extraer principios» por documento; en la pestaña
// Subir conviven tres forms (subir documento, crear colección e instalar
// colecciones por defecto). Un <form> sin nombre accesible no se expone como
// landmark «form» (mismo arreglo que #6627 /security y la PR hermana de
// /insider y /research/[ticker]). La página es server component: pin
// estructural por línea, patrón de library-collection-form.
const source = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/knowledge.json', 'utf8'));

const lineWith = (needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('/knowledge: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('el form de ticker del documento (pestaña Biblioteca)', () => {
        const lines = lineWith('setKnowledgeDocumentTicker.bind(null, selectedDocument.id)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('knowledge.tickerFormAria')}");
    });

    it('los forms de extracción de principios (uno por documento, tabla y tarjetas)', () => {
        const lines = lineWith('extractKnowledgePrinciples.bind(null, document.id)');
        expect(lines).toHaveLength(2);
        for (const line of lines) expect(line).toContain("aria-label={t('knowledge.extractFormAria', { title: document.title })}");
    });

    it('el form de subida de documento (pestaña Subir)', () => {
        const lines = lineWith('uploadKnowledgeDocumentResult');
        expect(lines.some((line) => line.includes("aria-label={t('knowledge.uploadFormAria')}"))).toBe(true);
    });

    it('el form de nueva colección (pestaña Subir)', () => {
        const lines = lineWith('createKnowledgeCollectionResult');
        expect(lines.some((line) => line.includes("aria-label={t('knowledge.collectionFormAria')}"))).toBe(true);
    });

    it('el form de instalar colecciones por defecto (pestaña Subir)', () => {
        const lines = lineWith('installKnowledgeDefaults');
        expect(lines.some((line) => line.includes("aria-label={t('knowledge.defaultsFormAria')}"))).toBe(true);
    });
});

describe('/knowledge: las claves de nombre accesible existen en es y en', () => {
    it('valores exactos', () => {
        expect(es.tickerFormAria).toBe('Asignar empresa al documento');
        expect(es.extractFormAria).toBe('Extraer principios de {title}');
        expect(es.uploadFormAria).toBe('Subir un documento');
        expect(es.collectionFormAria).toBe('Crear una colección');
        expect(es.defaultsFormAria).toBe('Instalar colecciones por defecto');
        expect(en.tickerFormAria).toBe('Assign company to document');
        expect(en.extractFormAria).toBe('Extract principles from {title}');
        expect(en.uploadFormAria).toBe('Upload a document');
        expect(en.collectionFormAria).toBe('Create a collection');
        expect(en.defaultsFormAria).toBe('Install default collections');
    });
});

describe('/knowledge: los forms por principio (aprobar/rechazar/fusionar/corregir) llevan nombre con el texto visible', () => {
    // Se montan por cada principio propuesto (aprobar + rechazar siempre,
    // fusionar si hay duplicado semántico, corregir en <details>) y varios
    // principios conviven en la lista: el nombre interpola lo que la
    // tarjeta muestra (el propio principio, su <h3>), patrón {name} de
    // /screeners. Pines contiguos: etiqueta + aria-label + action en la
    // misma línea (la fila condicional es una única línea física).
    it('aprobar', () => {
        const lines = lineWith("<MutationForm aria-label={t('knowledge.principleApproveFormAria', { principle: principle.principle })} action={decideKnowledgePrinciple.bind(null, principle.id, 'approve')}");
        expect(lines).toHaveLength(1);
    });

    it('rechazar', () => {
        const lines = lineWith("<MutationForm aria-label={t('knowledge.principleRejectFormAria', { principle: principle.principle })} action={decideKnowledgePrinciple.bind(null, principle.id, 'reject')}");
        expect(lines).toHaveLength(1);
    });

    it('fusionar duplicado', () => {
        const lines = lineWith("<MutationForm aria-label={t('knowledge.principleMergeFormAria', { principle: principle.principle })} action={mergeKnowledgePrinciple.bind(null, principle.id, principle.semantic_duplicate_of_id)}");
        expect(lines).toHaveLength(1);
    });

    it('corregir como nueva versión', () => {
        const lines = lineWith("<MutationForm aria-label={t('knowledge.principleReviseFormAria', { principle: principle.principle })} action={reviseKnowledgePrincipleResult.bind(null, principle.id)}");
        expect(lines).toHaveLength(1);
    });

    it('los nombres visibles para lector de pantalla son los esperados (es y en)', () => {
        expect(es.principleApproveFormAria).toBe('Aprobar el principio: {principle}');
        expect(es.principleRejectFormAria).toBe('Rechazar el principio: {principle}');
        expect(es.principleMergeFormAria).toBe('Fusionar el principio duplicado: {principle}');
        expect(es.principleReviseFormAria).toBe('Corregir como nueva versión el principio: {principle}');
        expect(en.principleApproveFormAria).toBe('Approve principle: {principle}');
        expect(en.principleRejectFormAria).toBe('Reject principle: {principle}');
        expect(en.principleMergeFormAria).toBe('Merge duplicate principle: {principle}');
        expect(en.principleReviseFormAria).toBe('Revise as new version: {principle}');
    });
});
