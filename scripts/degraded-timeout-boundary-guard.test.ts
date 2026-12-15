import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';

/**
 * Incidente /recomendaciones (2026-12-13): el aviso de timeout pintaba
 * texto bruto en vez de los segundos. Causa raíz: DEGRADED_TIMEOUT_SECONDS
 * vivía en components/ui/degraded-state.tsx ('use client') y los
 * loading.tsx / páginas servidor lo importaban de ahí; en el servidor esa
 * constante llega como referencia cliente, no como número, y al
 * interpolarla en ui.system.timedOutBody salía el error crudo.
 *
 * Reglas que fija este guard:
 *  1. El plazo vive en lib/ui/degraded-timeout.ts, sin 'use client'.
 *  2. Nadie importa DEGRADED_TIMEOUT_* desde degraded-state (ni el propio
 *     degraded-state lo define o reexporta).
 *  3. Cliente y servidor de /recomendaciones comparten presupuesto:
 *     loading.tsx usa RECOMMENDATIONS_TIMEOUT_MS/SECONDS y el cliente del
 *     motor lo aplica a /api/recommendations sin reintento de timeout.
 *  4. El mensaje al usuario es una línea limpia con {seconds} en es y en.
 */

const read = (rel: string) => readFileSync(path.join(process.cwd(), rel), 'utf8');

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(path.join(process.cwd(), dir), { withFileTypes: true })) {
    const rel = path.posix.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(rel));
    else if (/\.(ts|tsx)$/.test(entry.name)) out.push(rel);
  }
  return out;
}

test('el plazo degradado vive en un módulo compartido sin use client', () => {
  const shared = read('lib/ui/degraded-timeout.ts');
  assert.doesNotMatch(shared, /^\s*['"]use client['"]/m);
  assert.match(shared, /export const DEGRADED_TIMEOUT_MS = 15_000;/);
  assert.match(shared, /export const DEGRADED_TIMEOUT_SECONDS = DEGRADED_TIMEOUT_MS \/ 1000;/);
});

test('nadie importa la constante desde el módulo cliente degraded-state', () => {
  const offenders: string[] = [];
  for (const rel of [...walk('app'), ...walk('components'), ...walk('lib')]) {
    const src = read(rel);
    if (/import\s*\{[^}]*DEGRADED_TIMEOUT_(MS|SECONDS)[^}]*\}\s*from\s*['"][^'"]*degraded-state['"]/.test(src)) {
      offenders.push(rel);
    }
  }
  assert.deepEqual(offenders, [], `importan DEGRADED_TIMEOUT_* desde degraded-state: ${offenders.join(', ')}`);
  const degraded = read('components/ui/degraded-state.tsx');
  assert.doesNotMatch(degraded, /export const DEGRADED_TIMEOUT/);
  assert.match(degraded, /from '@\/lib\/ui\/degraded-timeout'/);
});

test('recomendaciones: esqueleto y servidor comparten el mismo presupuesto', () => {
  const loading = read('app/(root)/recomendaciones/loading.tsx');
  // Forma vigente: presupuesto de PÁGINA (universo en frío + lote), distinto
  // del de cliente.
  assert.match(loading, /timeoutMs=\{RECOMMENDATIONS_PAGE_TIMEOUT_MS\}/);
  assert.match(loading, /seconds: RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS/);
  assert.doesNotMatch(loading, /DEGRADED_TIMEOUT/);
  const client = read('lib/research/client.ts');
  assert.match(client, /RECOMMENDATIONS_MS: RECOMMENDATIONS_TIMEOUT_MS/);
  const noRetry = client.slice(client.indexOf('const NO_TIMEOUT_RETRY_PATHS'));
  assert.ok(
    noRetry.includes(String.raw`/^\/api\/recommendations(\/|\?|$)/`),
    'falta la ruta de recomendaciones en NO_TIMEOUT_RETRY_PATHS',
  );
  const shared = read('lib/research/recommendations.ts');
  assert.match(shared, /export const RECOMMENDATIONS_TIMEOUT_MS = 30_000;/);
});

test('el aviso de timeout es una línea limpia en es y en', () => {
  for (const locale of ['es', 'en'] as const) {
    const ui = JSON.parse(read(`lib/i18n/messages/${locale}/ui.json`)) as {
      system: { timedOutBody: string };
    };
    const body = ui.system.timedOutBody;
    assert.ok(body.includes('{seconds}'), `${locale}: falta {seconds}`);
    assert.ok(!body.includes('\n') && body.length <= 60, `${locale}: no es una línea limpia: ${body}`);
    assert.doesNotMatch(body, /DEGRADED|function|undefined|\[object/);
  }
});
