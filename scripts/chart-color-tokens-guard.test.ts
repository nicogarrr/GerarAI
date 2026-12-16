/**
 * Ratchet UI-14 (fase 1): los componentes ya migrados a roles de grafico no
 * pueden reintroducir hex/rgb(a) sueltos. AST sobre valores de codigo: los
 * comentarios (p. ej. mediciones de contraste documentadas) no cuentan.
 * Fases siguientes añaden sus archivos a MIGRATED al migrarse: la lista solo
 * crece. Excepciones documentadas fuera: PDF, exports autocontenidos,
 * Liquid Glass y marcas de terceros (no estan en la lista).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/chart-color-tokens-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const MIGRATED = [
  'components/portfolio/PortfolioNavChart.tsx',
  'components/research/ShareCapitalChart.tsx',
  // Fase 2 (canvas/markers):
  'components/research/CompanyTechnicalChart.tsx',
  'components/research/PriceEventsPanel.tsx',
  'lib/market/price-events.ts',
  // Fase 3 (paletas categoricas y exports):
  'components/research/FundamentalOverlayChart.tsx',
  'components/portfolio/PortfolioAllocation.tsx',
  'components/portfolio/allocation-colors.ts',
  'components/knowledge-graph/KnowledgeGraphCanvas.tsx',
  'lib/knowledge-graph/graph-model.ts',
  'app/(root)/knowledge-graph/page.tsx',
];

const INLINE_COLOR = /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{4}|[0-9a-f]{3})(?![\w-])|rgba?\([^)]+\)/i;

describe('ratchet de tokens de graficos (UI-14)', () => {
  for (const path of MIGRATED) {
    it(`${path}: sin colores inline en valores de codigo`, () => {
      const source = ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true);
      const offences: string[] = [];
      const walk = (node: ts.Node): void => {
        if ((ts.isStringLiteralLike(node) || ts.isTemplateLiteralToken(node)) && INLINE_COLOR.test(node.text)) {
          const { line } = source.getLineAndCharacterOfPosition(node.getStart());
          offences.push(`${path}:${line + 1} ${node.text}`);
        }
        ts.forEachChild(node, walk);
      };
      walk(source);
      assert.deepEqual(offences, []);
    });
  }
});
