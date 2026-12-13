import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const headerQuote = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
const headerBlock = readFileSync('components/research/HeaderQuoteBlock.tsx', 'utf8');

describe('guarda estructural: decisión compacta en la primera pantalla móvil', () => {
  it('solo en vista overview, oculta desde xl, y con compact y ticker', () => {
    // La compacta se resuelve contra el workspace (OverviewThesisMobileCard),
    // nunca desde el snapshot sin verificar, y se oculta desde xl porque la
    // completa vive en su panel de Resumen.
    expect(page).toMatch(/<div className="xl:hidden">\s*<Suspense fallback=\{<ThesisDecisionCard compact/);
    expect(page).toMatch(/<LiveThesisDecisionCard\s+compact\s+currency=\{currency\}/);
    // una sola instancia compacta: la completa vive en su panel
    expect((page.match(/<LiveThesisDecisionCard\s+compact/g) || []).length).toBe(1);
  });

  it('jerarquía primera pantalla: precio → decisión → OHLC/gráfico', () => {
    // La decisión entra por la ranura de HeaderQuoteBlock, no como hermana
    // anterior a la cotización (empujaba el precio fuera del viewport).
    expect(page).toMatch(/<HeaderQuoteBlock[\s\S]*?decision=\{activeView === 'overview' \? \(/);
    expect(headerBlock).toMatch(/<CompanyHeaderQuote[^>]*initialQuote=\{quote\}[^>]*>\{decision\}<\/CompanyHeaderQuote>/);
    // Dentro de CompanyHeaderQuote la ranura va tras el bloque de precio y
    // antes de la tira de métricas y del gráfico.
    const priceAt = headerQuote.indexOf('data-testid="company-header-price-block"');
    const slotAt = headerQuote.indexOf('{children}');
    const stripAt = headerQuote.indexOf('data-testid="company-metric-strip"');
    const chartAt = headerQuote.indexOf('<CompanyTechnicalWorkspace');
    expect(priceAt).toBeGreaterThan(-1);
    expect(slotAt).toBeGreaterThan(priceAt);
    expect(stripAt).toBeGreaterThan(slotAt);
    expect(chartAt).toBeGreaterThan(slotAt);
  });

  it('ambas tarjetas leen la misma cotización que la cabecera (headerQuotePromise): un solo precio actual por ficha', () => {
    // Completa (panel Resumen) y compacta (vía OverviewThesisMobileCard)
    // reciben la misma promesa que HeaderQuoteBlock reenvía como initialQuote.
    expect(page).toMatch(/<LiveThesisDecisionCard fairValue=\{canonicalFairValuePromise\} quote=\{headerQuotePromise\}/);
    expect(page).toMatch(/<OverviewThesisMobileCard[\s\S]*?quote=\{headerQuotePromise\}/);
    expect(page).toMatch(/<HeaderQuoteBlock[\s\S]*?quote=\{headerQuotePromise\}/);
  });
});

it('loads journal and management records when the canonical Sources tab opens', () => {
  const sourcesEntry = page.match(/case 'documents':([\s\S]*?)break;/)?.[1];
  expect(sourcesEntry).toContain("key: 'changes', promise: withResearchTelemetry('changes-workspace', () => getResearchChangesWorkspace(ticker))");
  expect(sourcesEntry).toContain("key: 'directiva', promise: withResearchTelemetry('management-credibility', () => getManagementCredibility(ticker))");
  expect(sourcesEntry).toContain("key: 'sources'");
});
