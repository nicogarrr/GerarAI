import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('#6260 guarda estructural: decisión compacta en la primera pantalla móvil', () => {
  it('solo en vista overview con tesis, oculta desde xl, y con compact y ticker', () => {
    expect(page).toMatch(
      /\{activeView === 'overview' && snapshot\.latest_thesis \? \(\s*<div className="mt-4 xl:hidden">\s*<Suspense fallback=\{<ThesisDecisionCard compact [^\n]*\/>\}>\s*<LiveThesisDecisionCard\s+compact\s+currency=\{company\.currency\}\s+fairValue=\{canonicalFairValuePromise\}\s+locale=\{locale\}\s+model=\{snapshot\.model_summary\}\s+quote=\{headerQuotePromise\}\s+quoteSymbol=\{decisionQuoteSymbol\}\s+thesis=\{snapshot\.latest_thesis\}\s+ticker=\{ticker\}\s*\/>\s*<\/Suspense>\s*<\/div>\s*\) : null\}/,
    );
    // una sola instancia compacta: la completa vive en su panel
    expect((page.match(/<LiveThesisDecisionCard\s+compact/g) || []).length).toBe(1);
  });

  it('ambas tarjetas leen la misma cotización que la cabecera (headerQuotePromise): un solo precio actual por ficha', () => {
    expect((page.match(/<LiveThesisDecisionCard[^>]*quote=\{headerQuotePromise\}|<LiveThesisDecisionCard\s+(?:compact\s+)?(?:[^>]*\s)?quote=\{headerQuotePromise\}/g) || []).length).toBe(2);
    // La cabecera se monta vía HeaderQuoteBlock, que reenvía la misma promesa a
    // CompanyHeaderQuote como initialQuote: se fijan los dos eslabones.
    expect(page).toMatch(/<HeaderQuoteBlock[^>]*quote=\{headerQuotePromise\}/);
    expect(readFileSync('components/research/HeaderQuoteBlock.tsx', 'utf8')).toMatch(/<CompanyHeaderQuote[^>]*initialQuote=\{quote\}/);
  });
});

it('loads journal and management records when the canonical Sources tab opens', () => {
  const sourcesEntry = page.match(/case 'documents':([\s\S]*?)break;/)?.[1];
  expect(sourcesEntry).toContain("key: 'changes', promise: withResearchTelemetry('changes-workspace', () => getResearchChangesWorkspace(ticker))");
  expect(sourcesEntry).toContain("key: 'directiva', promise: withResearchTelemetry('management-credibility', () => getManagementCredibility(ticker))");
  expect(sourcesEntry).toContain("key: 'sources'");
});
