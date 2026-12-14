import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

// P7: el agregado de validación histórica (IC95 Wilson, empresas distintas,
// muestra honesta) existía en GET /api/recommendations/history y en el
// Cerebro, pero ninguna pantalla lo leía. Este guard impide que el cableado
// frontend vuelva a desaparecer en silencio.

const here = dirname(fileURLToPath(import.meta.url));
const source = (rel: string) => readFileSync(join(here, '..', rel), 'utf8');

void test('la acción lee el historial del backend, no inventa el agregado', () => {
  const actions = source('lib/actions/recommendations.actions.ts');
  assert.ok(actions.includes('getRecommendationsHistory'), 'existe la acción de historial');
  assert.ok(
    actions.includes("'/api/recommendations/history'"),
    'la acción llama al endpoint real del backend',
  );
  assert.ok(actions.includes('unavailable'), 'un fallo se declara, no se finge «sin datos»');
});

void test('la página pinta el panel de validación histórica', () => {
  const page = source('app/(root)/recomendaciones/page.tsx');
  assert.ok(page.includes('RecommendationsHistoryPanel'), 'la vista monta el panel');
  assert.ok(page.includes('getRecommendationsHistory()'), 'la vista lee el historial');
});

void test('el panel enseña n honesta, IC95 y estados sin rellenar', () => {
  const panel = source('components/research/RecommendationsHistoryPanel.tsx');
  assert.ok(panel.includes('distinct_companies'), 'empresas distintas junto a la n');
  assert.ok(panel.includes('beat_benchmark_rate_ci95'), 'IC95 de Wilson visible');
  assert.ok(panel.includes('few_samples'), 'muestra pequeña declarada');
  assert.ok(panel.includes("'pending'"), 'estado pending sin cifra inventada');
  assert.ok(panel.includes("'no_data'"), 'estado no_data sin cifra inventada');
  assert.ok(panel.includes('by_score_bucket'), 'calibración por puntuación alcanzable');
});

void test('los textos es/en del historial existen y declaran el solape', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/recommendations.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/recommendations.json'));
  assert.ok(es.history.title.includes('Validación histórica'), 'ES titula el panel');
  assert.ok(en.history.title.includes('Historical validation'), 'EN titula el panel');
  assert.ok(es.history.note.includes('solaparse'), 'ES declara el solape de observaciones');
  assert.ok(en.history.note.includes('overlap'), 'EN declara el solape de observaciones');
});
