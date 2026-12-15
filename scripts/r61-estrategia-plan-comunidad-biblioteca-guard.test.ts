/**
 * Frente Estrategia/Plan/Comunidad/Biblioteca (r61): vacíos con salida y
 * conteos que cuadran.
 *
 * - Biblioteca: el aviso de fragmentos pendientes tiene botón de lote
 *   seguro (backend acotado, sin borrar el índice) y las tarjetas de
 *   conteo enlazan a su sección.
 * - Comunidad: sin lectura de alertas no se inventa el hueco «sin
 *   alerta» y la truncación a 50 seguidas se declara con conteos.
 * - Estrategia: solo la última corrida por estrategia a la vista; las
 *   anteriores quedan plegadas y contadas.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/r61-estrategia-plan-comunidad-biblioteca-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const knowledge = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const actions = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');
const button = readFileSync('components/knowledge/LibraryIndexBackfillButton.tsx', 'utf8');
const comunidad = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
const estrategias = readFileSync('app/(root)/propicks/estrategias/page.tsx', 'utf8');
const route = readFileSync('data-engine/app/api/routes/knowledge.py', 'utf8');

describe('r61 biblioteca backfill', () => {
  it('el aviso de pendientes ofrece indexar un lote seguro', () => {
    // El botón conserva la condición y recibe los contadores para explicar el lote.
    assert.match(knowledge, /library\.indexTotals\.pending_chunks > 0 \? \(\s*<LibraryIndexBackfillButton\s+indexedChunks=\{library\.indexTotals\.indexed_chunks\}\s+totalChunks=\{library\.indexTotals\.chunks\}\s+pendingChunks=\{library\.indexTotals\.pending_chunks\}\s*\/>/);
    assert.match(button, /data-testid="library-index-backfill"/);
    assert.match(actions, /\/api\/knowledge\/index\/backfill-missing/);
    assert.match(actions, /timeoutMs: 50_000/);
  });

  it('la ruta acota el lote y no filtra errores internos', () => {
    assert.match(route, /@router\.post\("\/index\/backfill-missing"\)/);
    assert.match(route, /limit_chunks: int = Query\(default=300, ge=1, le=1000\)/);
    assert.match(route, /"errors": len\(errors\)/);
    assert.doesNotMatch(route, /rebuild_tenant/);
  });

  it('copy es/en del botón y conteos enlazados', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/knowledge.json', 'utf8'));
    assert.ok(es.indexBackfill && en.indexBackfill);
    assert.match(es.indexBackfillDone, /\{remaining\}/);
    assert.match(en.indexBackfillDone, /\{remaining\}/);
    assert.match(knowledge, /href: '#documentos'/);
    assert.match(knowledge, /href: '#colecciones'/);
  });
});

describe('r61 comunidad y estrategia', () => {
  it('sin alertas leídas no hay hueco inventado y la truncación se declara', () => {
    assert.match(comunidad, /const followedWithoutAlert = alerts\.ok \?/);
    assert.match(comunidad, /hubWatchlistTruncated/);
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));
    assert.match(es.forum.hubWatchlistTruncated, /\{shown\}.*\{total\}/);
    assert.match(en.forum.hubWatchlistTruncated, /\{shown\}.*\{total\}/);
  });

  it('estrategia: últimas a la vista, anteriores plegadas y contadas', () => {
    assert.match(estrategias, /\{latest\.map\(\(a\) => <StrategyAuditCard/);
    assert.match(estrategias, /data-testid="strategy-audit-history"/);
    assert.match(estrategias, /propicks\.audit\.counts/);
    assert.doesNotMatch(estrategias, /\{audits\.map\(\(a\) => <StrategyAuditCard/);
  });
});
