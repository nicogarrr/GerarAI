/** Auditoría visual 2026-12-12: en /recomendaciones la cifra principal era
 * un «72/100» sin etiqueta y los enlaces de cada fila medían ~20 px de
 * alto en móvil. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const ranking = readFileSync('components/research/RecommendationsRanking.tsx', 'utf8');

test('la puntuación va etiquetada y los enlaces son táctiles', () => {
    assert.match(ranking, /recommendations\.row\.scoreLabel/);
    assert.ok((ranking.match(/inline-flex min-h-11 items-center/g) ?? []).length >= 3);
});
