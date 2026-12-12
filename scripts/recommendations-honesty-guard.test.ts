import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

// Motor de recomendaciones: investigación, no asesoramiento financiero.
// El aviso «Not financial advice» tiene que estar junto a cada recomendación:
// en el motor (toda respuesta de la API), en la vista mínima y en los textos.

const here = dirname(fileURLToPath(import.meta.url));
const source = (rel: string) => readFileSync(join(here, '..', rel), 'utf8');

void test('el motor incluye el aviso en cada recomendación', () => {
  const engine = source('data-engine/app/services/recommendation_engine.py');
  assert.ok(engine.includes('Not financial advice'), 'el motor debe llevar el aviso');
  assert.ok(
    engine.includes('DISCLAIMER_ES') && engine.includes('DISCLAIMER_EN'),
    'aviso en es y en',
  );
  // La recomendación lo lleva en su payload, no solo en una constante.
  assert.ok(engine.includes('"disclaimer": self.disclaimer') || engine.includes('disclaimer=disclaimer'), 'el disclaimer viaja en la recomendación');
  assert.ok(engine.includes('def to_dict'), 'la recomendación se serializa con disclaimer');
  const dict = engine.slice(engine.indexOf('def to_dict'));
  assert.ok(dict.includes('"disclaimer"'), 'to_dict incluye el disclaimer');
});

void test('el aviso vive una vez en la cabecera del ranking, no por fila (textos utiles 8450)', () => {
  // La vista volvió: /recomendaciones ya no redirige a /research, pinta el
  // ranking del cerebro (API por lotes) y el aviso junto a cada veredicto.
  // El «Not financial advice» se sigue exigiendo donde vive la decisión
  // publicada: el documento de tesis.
  const page = source('app/(root)/recomendaciones/page.tsx');
  assert.ok(!page.includes("redirect('/research')"), 'la vista recuperada no redirige a /research');
  assert.ok(page.includes('getRecommendations'), 'la vista usa la API por lotes');
  assert.ok(page.includes('disclaimer'), 'la vista pinta el aviso junto a los veredictos');
  const ranking = source('components/research/RecommendationsRanking.tsx');
  assert.ok(!ranking.includes('disclaimerShort'), 'sin descargo repetido por fila: una sola indicacion donde se decide');
  assert.ok(ranking.includes('bloques de datos'), 'la confianza se explica como cobertura de datos');
  assert.ok(ranking.includes('mainGap'), 'cada fila muestra su hueco principal');
  const thesis = source('app/(root)/research/[ticker]/tesis/page.tsx');
  assert.ok(thesis.includes("t('research.thesisDoc.disclaimer')"), 'el documento de tesis pinta el aviso');
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.ok(es.thesisDoc.disclaimer.includes('No es asesoramiento financiero'), 'ES conserva el aviso en la tesis');
  assert.ok(en.thesisDoc.disclaimer.includes("isn't financial advice"), 'EN conserva el aviso en la tesis');
});

void test('to_dict expone el desglose de puntos y la cobertura de confianza', () => {
  // Sin estos campos en el payload, la vista no puede pintar la barra de
  // puntos por bloque ni «N de 10 bloques de datos» con su tope visible.
  const engine = source('data-engine/app/services/recommendation_engine.py');
  assert.ok(engine.includes('def to_dict'), 'la recomendación se serializa');
  const dict = engine.slice(engine.indexOf('def to_dict'));
  assert.ok(dict.includes('"score_components"'), 'to_dict expone _score_components');
  assert.ok(dict.includes('"confidence_blocks_present"'), 'to_dict expone los bloques presentes');
  assert.ok(dict.includes('"confidence_blocks_total"'), 'to_dict expone el total de bloques');
  assert.ok(dict.includes('"confidence_cap_reason"'), 'to_dict expone el motivo del tope');
});

void test('los textos es/en llevan el aviso y la aclaración de no-orden', () => {
  // La aclaración de no-orden vive en el disclaimer del documento de tesis,
  // donde se publica la decisión (la vista de ranking lleva su propio aviso).
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.ok(es.thesisDoc.disclaimer.includes('No es asesoramiento financiero'), 'ES conserva el aviso');
  assert.ok(en.thesisDoc.disclaimer.includes("isn't financial advice"), 'EN conserva el aviso');
  assert.ok(es.thesisDoc.disclaimer.includes('recomendación de compra o venta'), 'ES conserva la aclaración de no-orden');
  assert.ok(en.thesisDoc.disclaimer.includes('recommendation to buy or sell'), 'EN conserva la aclaración de no-orden');
});

void test('las fuentes apagadas viajan en el payload de la API', () => {
  // La honestidad sobre fuentes apagadas o no cableadas queda en el contrato
  // de la API: to_dict las serializa (la vista de ranking las hereda).
  const engine = source('data-engine/app/services/recommendation_engine.py');
  assert.ok(engine.includes('"disabled_sources": self.disabled_sources'), 'to_dict serializa disabled_sources');
});

void test('la API solo lee: la comprobación de conducta está en pytest', () => {
  // test_the_recommendations_api_only_reads inspecciona los métodos reales del router
  // (no el texto del fichero, que se rompía con palabras como «border»).
  const route = source('data-engine/app/api/routes/recommendations.py');
  assert.ok(route.includes('@router.get'), 'solo rutas GET');
  const engine = source('data-engine/app/services/recommendation_engine.py');
  assert.ok(engine.includes('no persiste nada'), 'el motor declara que no persiste');
});
