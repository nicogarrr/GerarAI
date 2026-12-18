import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Test con sesión 16-dic-2026 (nota 6,4): en /research, «Valorables» salía
// N/D y «Recuento parcial: no se pudieron leer todas las empresas» aunque la
// clasificación terminara bien: ValuableCount abandonaba la promesa a los
// 15 s (la clasificación en frío son ~15 lotes lean en oleadas tras los
// snapshots visibles) y pintaba N/D. Además la nota parcial no daba el
// conteo real leídas/total ni reintento, y las sesiones mezcladas solo
// declaraban el rango de fechas, no cuántos precios eran de cada sesión.
const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
const loadSnapshots = readFileSync('lib/research/load-snapshots.ts', 'utf8');

test('el contador de Valorables no abandona la clasificación por plazo', () => {
    const count = page.slice(
        page.indexOf('async function ValuableCount'),
        page.indexOf('async function PricedCompanyGrid'),
    );
    assert.ok(count.length > 0, 'ValuableCount existe');
    assert.ok(!count.includes('DEGRADED_TIMEOUT_MS'), 'sin abandono a los 15 s: N/D solo si la clasificación falla');
    assert.ok(!count.includes('Promise.race'), 'espera la clasificación completa');
    assert.match(count, /await classificationPromise\.catch/);
});

test('la nota parcial declara leídas/total y ofrece reintento', () => {
    assert.match(page, /research\.scopePartialCounts/);
    assert.match(page, /research\.scopePartialRetry/);
    assert.match(page, /read=\{thesisCompanies\.length - unreadableClassified\}/);
    assert.match(page, /total=\{thesisCompanies\.length\}/);
});

test('un lote grande fallido se reintenta en mitades; ante presión, no se parte', () => {
    assert.match(loadSnapshots, /SNAPSHOT_SPLIT_MIN_TICKERS = 26/);
    assert.match(loadSnapshots, /batch\.slice\(0, mid\)/);
    assert.match(loadSnapshots, /const found = snapshotPressure\(error\);/);
});

test('presión corta en frío no abandona la cola ni el reintento es un Link a la misma URL', () => {
    // Frío 16-dic-2026 (prod main-7ebad7b9): parcial 1.500/2.136 y
    // Valorables 400* frente a 560 en caliente; «Reintentar» acabó en
    // error boundary persistente. La cola presionada se re-lee tras el
    // Retry-After en rondas acotadas y el reintento manual recarga de
    // verdad (ancla nativa, como BackendOffline).
    assert.match(loadSnapshots, /SNAPSHOT_PRESSURE_MAX_ROUNDS = 2/);
    assert.match(loadSnapshots, /SNAPSHOT_PRESSURE_MAX_WAIT_MS = 5_000/);
    assert.match(loadSnapshots, /await sleep\(retryAfterMs\);/);
    const note = page.slice(page.indexOf('function ScopePartialNote'), page.indexOf('async function ValuableCount'));
    assert.match(note, /<a className=/);
    assert.ok(!note.includes('<Link '), 'Link a la misma URL: no-op/refresco suave del App Router');
});

test('una sola fecha de corte canónica declarada y variación declarada', () => {
    assert.match(page, /CanonicalCutoffLine/);
    assert.match(page, /canonicalCutoff\(sessionValues\)/);
    assert.match(page, /research\.changeStaleReason/);
    assert.match(page, /research\.sessionDateVs/);
    assert.match(page, /latestSessionDate=\{latestSessionDate\}/);
});
