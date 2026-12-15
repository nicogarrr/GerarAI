/** Copy visible del detalle de nodo del grafo: «descripción» con tilde. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('el aviso de descripción ausente lleva tilde', () => {
    // Forma vigente: el literal vive en el diccionario (carril C).
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/knowledgeGraph.json', 'utf8'));
    assert.ok(dict.detail.absentReason.description.includes('El grafo no guarda descripción para este tipo de nodo.'));
    assert.ok(!dict.detail.absentReason.description.includes('no guarda descripcion'));
});
