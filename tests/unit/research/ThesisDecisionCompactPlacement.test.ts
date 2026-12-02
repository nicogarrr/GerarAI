import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('#6260 guarda estructural: decisión compacta en la primera pantalla móvil', () => {
  it('solo en vista overview con tesis, oculta desde xl, y con compact y ticker', () => {
    expect(page).toMatch(
      /\{activeView === 'overview' && snapshot\.latest_thesis \? \(\s*<div className="mt-4 xl:hidden">\s*<ThesisDecisionCard\s+compact\s+currency=\{company\.currency\}\s+locale=\{locale\}\s+model=\{snapshot\.model_summary\}\s+thesis=\{snapshot\.latest_thesis\}\s+ticker=\{ticker\}\s*\/>\s*<\/div>\s*\) : null\}/,
    );
    // una sola instancia compacta: la completa vive en su panel
    expect((page.match(/<ThesisDecisionCard\s+compact/g) || []).length).toBe(1);
  });
});
