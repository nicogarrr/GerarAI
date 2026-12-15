/**
 * Guard anti-ruido interno en textos de usuario (orden 2026-12-12: «ruido y
 * texto bruto interno fuera; a un usuario real no le importa todo eso»).
 *
 * Escanea los valores de lib/i18n/messages/{es,en}/*.json buscando jerga de
 * infraestructura que nunca debe ver un usuario (tombstone, TTL, nombres de
 * servicios internos, variables de entorno, feature flags). La única
 * excepción conocida es la página legal de la landing, que hoy describe la
 * infraestructura con nombres propios; queda en baseline EXACTO: si alguien
 * la limpia (frente textos-útiles), este guard se pone rojo y hay que
 * retirar la entrada, no dejarla pudrirse. Cualquier aparición nueva fuera
 * del baseline es roja.
 *
 * Ejecutar: node --test scripts/i18n-internal-noise-guard.test.mjs
 * (también corre dentro de npm run test:guards por descubrimiento).
 */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';

const TERMS = [
  'tombstone',
  'TTL',
  'Qdrant',
  'MinIO',
  'Garage',
  'MongoDB',
  'Dramatiq',
  'NEXT_PUBLIC_',
  'kill-switch',
  'feature flag',
];

// Baseline exacto a 2026-12-12: solo landing.json (es y en), página legal.
const BASELINE = {
  // La landing EN se limpió: TTL y tombstone ya no aparecen (fuera del baseline).
  'en/landing.json': ['Garage', 'MinIO', 'MongoDB', 'Qdrant'],
  // La landing ES también se limpió.
  'es/landing.json': ['Garage', 'MinIO', 'MongoDB', 'Qdrant'],
};

function values(node, out = []) {
  if (typeof node === 'string') out.push(node);
  else if (Array.isArray(node)) for (const item of node) values(item, out);
  else if (node && typeof node === 'object') for (const item of Object.values(node)) values(item, out);
  return out;
}

function scan() {
  const found = {};
  for (const lang of ['es', 'en']) {
    const dir = join('lib', 'i18n', 'messages', lang);
    for (const file of readdirSync(dir).filter((f) => f.endsWith('.json')).sort()) {
      const texts = values(JSON.parse(readFileSync(join(dir, file), 'utf8')));
      const hits = TERMS.filter((term) => texts.some((t) => t.includes(term))).sort();
      if (hits.length) found[`${lang}/${file}`] = hits;
    }
  }
  return found;
}

test('sin jerga interna nueva en textos es/en (baseline exacto)', () => {
  assert.deepEqual(
    scan(),
    BASELINE,
    'ruido interno en i18n distinto del baseline: limpia el texto o, si limpiaste la landing, retira su entrada del baseline',
  );
});
