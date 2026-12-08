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

void test('la vista mínima muestra el aviso junto a la recomendación', () => {
  const page = source('app/(root)/recomendaciones/page.tsx');
  assert.ok(page.includes("t('recommendations.disclaimer')"), 'la vista usa la clave del aviso');
  const occurrences = page.split("t('recommendations.disclaimer')").length - 1;
  assert.ok(occurrences >= 2, 'el aviso aparece arriba y junto a la recomendación');
  assert.ok(page.includes("t('recommendations.notAnOrder')"), 'la vista aclara que no es una orden');
});

void test('los textos es/en llevan el aviso y la aclaración de no-orden', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/recommendations.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/recommendations.json'));
  assert.ok(es.disclaimer.includes('Not financial advice'), 'ES conserva el aviso');
  assert.ok(en.disclaimer.includes('Not financial advice'), 'EN conserva el aviso');
  assert.ok(es.notAnOrder.includes('no es una orden'), 'ES conserva la aclaración');
  assert.ok(en.notAnOrder.includes('not a buy or sell order'), 'EN conserva la aclaración');
});

void test('la vista mínima muestra las fuentes apagadas o no cableadas', () => {
  const page = source('app/(root)/recomendaciones/page.tsx');
  assert.ok(page.includes("t('recommendations.sections.disabled')"), 'la vista usa la clave de fuentes apagadas');
  assert.ok(page.includes('recommendation.disabled_sources'), 'la vista pinta disabled_sources');
  const es = JSON.parse(source('lib/i18n/messages/es/recommendations.json'));
  assert.ok(es.sections.disabled.includes('apagadas'), 'ES conserva el literal');
});

void test('la API no escribe ni ordena: solo GET de lectura', () => {
  const route = source('data-engine/app/api/routes/recommendations.py');
  assert.ok(route.includes('@router.get'), 'solo rutas GET');
  assert.ok(!route.includes('@router.post') && !route.includes('@router.put') && !route.includes('@router.delete'), 'sin escrituras');
  assert.ok(!route.toLowerCase().includes('order'), 'la ruta no menciona órdenes');
  const engine = source('data-engine/app/services/recommendation_engine.py');
  assert.ok(engine.includes('no persiste nada'), 'el motor declara que no persiste');
});
