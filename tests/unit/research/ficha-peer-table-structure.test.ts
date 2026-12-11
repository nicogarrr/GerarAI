import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { metricLabel } from '@/lib/research/metric-labels';
import { legacyResearchRedirect } from '@/lib/research/research-views';
import { formatPeerValue } from '@/lib/research/peer-format';

// La página de la ficha (async RSC con ~40 lecturas) no es montable en vitest
// (mismo criterio que ficha-news-reuse-structure): la tabla de pares queda
// guardada por inspección estructural del código real, y el formato de celda
// por pruebas directas de formatPeerValue.
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const peersBlock = page.slice(
  page.indexOf('const buildPeersSection'),
  page.indexOf('const buildValuationContent'),
);

describe('ficha: tabla de comparación de pares', () => {
  it('solo se pinta con al menos 2 compañías y alguna métrica', () => {
    expect(peersBlock).toContain(
      'peerComparison && peerComparison.metrics.length > 0 && peerComparison.companies.length > 1',
    );
    // La guarda envuelve el Panel de la tabla: sin ella no hay tabla.
    const guardAt = peersBlock.indexOf('peerComparison.companies.length > 1');
    const panelAt = peersBlock.indexOf("title={t('research.fichaPeerTableTitle')}");
    expect(guardAt).toBeGreaterThanOrEqual(0);
    expect(panelAt).toBeGreaterThan(guardAt);
  });

  it('cada ticker enlaza a su propia ficha con objetivo táctil de 44 px', () => {
    expect(peersBlock).toContain(
      '<Link className="inline-flex min-h-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(peer.ticker)}`}>{peer.ticker}</Link>',
    );
  });

  it('una métrica ausente pasa por formatPeerValue: «Sin datos», nunca 0', () => {
    expect(peersBlock).toContain('formatPeerValue(peer.metrics[metric]?.value, metric, locale, t)');
    expect(formatPeerValue(undefined, 'roic')).toBe('Sin datos');
    expect(formatPeerValue(null, 'roic')).toBe('Sin datos');
    expect(formatPeerValue(undefined, 'roic', 'en')).toBe('No data');
    expect(formatPeerValue(undefined, 'roic')).not.toContain('0');
  });

  it('traduce métricas de comparables e insufficient_data sin fugas snake_case', () => {
    expect(peersBlock).toContain('metricLabel(metric, locale)');
    expect(peersBlock).not.toContain('<div className="text-sm text-gray-200">{metric}</div>');
    expect(peersBlock).toContain('termLabel(item, locale)');
    expect(peersBlock).not.toContain("insufficient_data.join(', ')");
    expect(metricLabel('revenue_growth_3y', 'es')).toBe('Crecimiento de ingresos (3 años)');
    expect(metricLabel('revenue_growth_3y', 'en')).toBe('Revenue growth (3 years)');
  });

  it('la URL histórica de tesis lleva al ancla exterior, antes del historial cerrado', () => {
    expect(legacyResearchRedirect('/research/MSFT', '?view=tesis')).toBe('/research/MSFT?section=tesis-actual');

    const thesisStart = page.indexOf('const buildThesisContent');
    const thesisEnd = page.indexOf('const buildChangesContent', thesisStart);
    const sectionsStart = page.indexOf('let sections: TabSection[]');
    const nextTab = page.indexOf("} else if (activeView === 'valuation')", sectionsStart);
    expect(thesisStart).toBeGreaterThanOrEqual(0);
    expect(thesisEnd).toBeGreaterThan(thesisStart);
    expect(sectionsStart).toBeGreaterThanOrEqual(0);
    expect(nextTab).toBeGreaterThan(sectionsStart);
    const overviewSections = page.slice(sectionsStart, nextTab);
    expect(overviewSections).toContain("if (activeView === 'overview')");
    expect(overviewSections).toMatch(/optionalSection\('tesis-actual', t\('research\.fichaSecTesis'\), buildThesisContent\)/);
    expect(page).toMatch(/return \{ id, title, node: <DeferredResearchSection build=\{build\}/);
    expect(page).toMatch(/<section[^>]*id=\{section.id\}[^>]*>\s*\{section.title[^\n]*\n\s*\{section.node\}/);

    const thesisBlock = page.slice(thesisStart, thesisEnd);
    const history = thesisBlock.match(/<details\b[^>]*data-testid="thesis-version-history"[^>]*>([\s\S]*?)<\/details>/);
    expect(history?.[0]).not.toBeUndefined();
    expect(history?.[0].split('>', 1)[0]).not.toMatch(/\sopen(?:\s|=|$)/);
    expect(history?.[1].trimStart()).toMatch(/^<summary\b/);
    // El destino existe incluso con historial cerrado: lo aporta el envoltorio.
    expect(history?.[0]).not.toContain('id="tesis-actual"');
    expect(thesisBlock).not.toContain('id="tesis-actual"');
  });
});
