import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Jerarquía de la primera pantalla de la ficha (<xl): identidad → pestañas
// → precio → decisión → OHLC/gráfico. Antes la decisión compacta iba antes
// del precio con las 3 cifras apiladas (~200px) y doble margen superior:
// el precio grande quedaba fuera del primer viewport móvil con tesis.

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const headerQuote = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
const decisionCard = readFileSync('components/research/ThesisDecisionCard.tsx', 'utf8');
const skeleton = readFileSync('components/research/CompanyHeaderQuoteSkeleton.tsx', 'utf8');

test('la decisión compacta entra tras el precio, no antes de la cotización', () => {
  assert.match(page, /<HeaderQuoteBlock[\s\S]*?decision=\{activeView === 'overview' \? \(/);
  const priceAt = headerQuote.indexOf('data-testid="company-header-price-block"');
  const slotAt = headerQuote.indexOf('{children}');
  const stripAt = headerQuote.indexOf('data-testid="company-metric-strip"');
  assert.ok(priceAt > -1 && slotAt > priceAt && stripAt > slotAt);
});

test('la compacta pinta las 3 cifras en una fila y sin doble margen', () => {
  // Condición vigente (#9200+): la fila de 3 cifras aplica también al modo responsive.
  assert.match(decisionCard, /compact \|\| responsive \? 'grid-cols-3 gap-2' : ''/);
  assert.match(decisionCard, /compact \|\| responsive \? '' : 'mt-4'/);
  assert.doesNotMatch(page, /<div className="mt-4 xl:hidden">/);
});

test('el esqueleto reserva la decisión solo en overview con tesis', () => {
  assert.match(page, /withDecision=\{activeView === 'overview' && Boolean\(snapshot\.latest_thesis\)\}/);
  // Forma vigente: la reserva va envuelta en {!compact && withDecision ? ( ...
  assert.match(skeleton, /\{!compact && withDecision \? \(/);
  assert.match(skeleton, /h-\[220px\] space-y-3[^"]*xl:hidden/);
});

test('la identidad no suma una fila propia para la tenencia', () => {
  // Forma vigente: la línea de sector cierra el condicional (</> : null}) antes de la insignia.
  assert.match(page, /sectorIndustryLine\(company\.sector, company\.industry, locale\)\}<\/> : null\} <span[^>]*>· <Target/);
});
