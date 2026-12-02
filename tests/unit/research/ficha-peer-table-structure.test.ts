import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { metricLabel } from '@/lib/research/metric-labels';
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

  it('?view=tesis prioriza #tesis-actual antes del historial plegado en <details>', () => {
    const tesisBlock = page.slice(
      page.indexOf('const buildThesisContent'),
      page.indexOf('const buildMoatContent'),
    );
    const currentAt = tesisBlock.indexOf('id="tesis-actual"');
    const historyAt = tesisBlock.indexOf('data-testid="thesis-version-history"');
    expect(currentAt).toBeGreaterThan(-1);
    expect(historyAt).toBeGreaterThan(currentAt);
    expect(tesisBlock).toContain('<details className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5" data-testid="thesis-version-history">');
  });
});
