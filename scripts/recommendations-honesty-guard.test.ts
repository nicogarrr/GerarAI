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

void test('el aviso vive junto a la decisión publicada (vista mínima retirada en #7300)', () => {
  // #7300: /recomendaciones quedó huérfana (motor antiguo que ya no alimenta
  // la decisión publicada) y redirige a /research. El «Not financial advice»
  // se exige ahora donde vive la recomendación: el documento de tesis.
  const page = source('app/(root)/recomendaciones/page.tsx');
  assert.ok(page.includes("redirect('/research')"), 'la vista retirada redirige a /research');
  const thesis = source('app/(root)/research/[ticker]/tesis/page.tsx');
  assert.ok(thesis.includes("t('research.thesisDoc.disclaimer')"), 'el documento de tesis pinta el aviso');
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.ok(es.thesisDoc.disclaimer.includes('No es asesoramiento financiero'), 'ES conserva el aviso en la tesis');
  assert.ok(en.thesisDoc.disclaimer.includes("isn't financial advice"), 'EN conserva el aviso en la tesis');
});

void test('los textos es/en llevan el aviso y la aclaración de no-orden', () => {
  // #7300 retiró la vista de recomendaciones: la aclaración de no-orden vive
  // en el disclaimer del documento de tesis, donde se publica la decisión.
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.ok(es.thesisDoc.disclaimer.includes('No es asesoramiento financiero'), 'ES conserva el aviso');
  assert.ok(en.thesisDoc.disclaimer.includes("isn't financial advice"), 'EN conserva el aviso');
  assert.ok(es.thesisDoc.disclaimer.includes('recomendación de compra o venta'), 'ES conserva la aclaración de no-orden');
  assert.ok(en.thesisDoc.disclaimer.includes('recommendation to buy or sell'), 'EN conserva la aclaración de no-orden');
});

void test('las fuentes apagadas viajan en el payload de la API', () => {
  // La vista mínima se retiró con #7300; la honestidad sobre fuentes apagadas
  // o no cableadas queda en el contrato de la API: to_dict las serializa.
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
