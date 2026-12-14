import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

// Las tarjetas de valoración del screener ocupaban media pantalla cada una
// (p-5, métricas apiladas a text-xl/2xl). Compactas sin perder ningún dato:
// cabecera ticker+margen, métricas en dos columnas y el mismo detalle.
test('valuation summary card is compact and keeps every datum', () => {
  const s = readFileSync('components/research/ValuationSummaryGrid.tsx', 'utf8');
  // Densidad: sin padding grande ni cifras enormes apiladas.
  assert.ok(s.includes('rounded-lg border border-gray-800 bg-surface-1 p-3'));
  assert.ok(!s.includes('p-4 sm:p-5'));
  assert.ok(!s.includes('text-2xl font-bold tabular-nums'));
  assert.ok(!s.includes('CanonicalFairValueInline emphasis'));
  assert.ok(s.includes('grid grid-cols-2 gap-x-3 gap-y-2.5'));
  assert.ok(s.includes('gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4'));
  // Datos intactos: margen en cabecera, valor justo, veredicto, DCF inverso,
  // Piotroski y el detalle desplegable con evidencias y Altman.
  for (const hook of [
    'data-testid="valuation-margin"',
    'data-testid="valuation-verdict"',
    'data-testid="reverse-dcf-base-rate-reach"',
    'data-testid="reverse-dcf-base-rate-missing"',
    'data-testid="altman-explain"',
    'CanonicalFairValueInline',
    'valuationSummary.margin',
    'valuationSummary.fairValue',
    'valuationSummary.reverseDcf',
    'valuationSummary.piotroski',
    'valuationSummary.details',
    '<Evidence evidence={signal.evidence} />',
    '<Evidence evidence={z.evidence ?? []} />',
    'min-h-11',
  ]) assert.ok(s.includes(hook), `falta ${hook}`);
});
