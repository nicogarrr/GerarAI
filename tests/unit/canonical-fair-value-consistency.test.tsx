import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { mockResearchRequest, mockRequireUser, mockWatchlistEntry } = vi.hoisted(() => ({
  mockResearchRequest: vi.fn(),
  mockRequireUser: vi.fn(),
  mockWatchlistEntry: vi.fn(),
}));

vi.mock('@/lib/research/client', () => ({
  jsonBody: (v: unknown) => JSON.stringify(v),
  researchRequest: mockResearchRequest,
}));
vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: mockRequireUser,
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
  getWatchlistEntryData: mockWatchlistEntry,
  getWatchlistState: vi.fn(),
}));
vi.mock('@/lib/actions/market-workspace.actions', () => ({
  getResearchCompaniesBasics: vi.fn(),
  getResearchCompanyBasics: vi.fn(),
}));
vi.mock('@/lib/market/dated-change', () => ({
  fetchDatedChanges: vi.fn().mockResolvedValue({}),
}));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({
  fetchHoldingSignals: vi.fn(),
}));
vi.mock('@/lib/actions/portfolio.actions', () => ({
  getPortfolioSummary: vi.fn(),
}));
vi.mock('@/lib/actions/alerts.actions', () => ({
  getRecentTriggeredAlerts: vi.fn(),
  getUserAlerts: vi.fn(),
}));

import { FairValueLine } from '@/components/portfolio/HoldingSignals';
import EnhancedProPicksContent from '@/components/proPicks/EnhancedProPicksContent';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { getHomeOpportunities } from '@/lib/actions/home-overview.actions';
import { getFairValueReading } from '@/lib/actions/screener.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import { readFileSync } from 'node:fs';

describe('canonical fair value consistency', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRequireUser.mockResolvedValue({ id: 'user-1' });
  });

  it('getFairValueReading extracts currency, stale and method from backend response', async () => {
    mockResearchRequest.mockResolvedValueOnce({
      value: 185.5,
      source: 'motor',
      label: 'Motor de valoración · valor esperado',
      publishable: true,
      as_of: '2026-11-28',
      currency: 'USD',
      stale: true,
      method_label: 'DCF multietapa',
      warnings: ['Tope aplicado'],
    });

    const reading = await getFairValueReading('AAPL');
    expect(reading).toEqual({
      value: 185.5,
      source: 'motor',
      label: 'Motor de valoración · valor esperado',
      publishable: true,
      asOf: '2026-11-28',
      currency: 'USD',
      stale: true,
      method: 'DCF multietapa',
      warnings: ['Tope aplicado'],
    });
  });

  it('getHomeOpportunities guards cross-currency mismatches and converts GBp/GBP subunits', async () => {
    mockResearchRequest.mockImplementation(async (path: string) => {
      if (path.startsWith('/api/screeners/real')) {
        return {
          screener: [
            { symbol: 'CGEO.L', has_fundamentals: true },
            { symbol: 'MISM.DE', has_fundamentals: true },
          ],
          refreshing: false,
          unavailable: false,
          universe_size: 2,
        };
      }
      if (path === '/api/market/quotes/batch') {
        return {
          quotes: {
            'CGEO.L': { price: 4000, currency: 'GBp', price_kind: 'close', price_as_of: '2026-11-28' },
            'MISM.DE': { price: 100, currency: 'EUR', price_kind: 'close', price_as_of: '2026-11-28' },
          },
        };
      }
      if (path.includes('CGEO.L/fair-value')) {
        return {
          value: 60,
          source: 'tesis',
          label: 'Tesis publicada v2',
          publishable: true,
          as_of: '2026-11-20',
          currency: 'GBP',
          stale: false,
        };
      }
      if (path.includes('MISM.DE/fair-value')) {
        return {
          value: 200,
          source: 'motor',
          label: 'Motor de valoración · valor esperado',
          publishable: true,
          as_of: '2026-11-20',
          currency: 'USD',
          stale: false,
        };
      }
      return null;
    });
    mockWatchlistEntry.mockImplementation(async (sym: string) => {
      if (sym === 'CGEO.L') return { price: 4000, currency: 'GBp' };
      if (sym === 'MISM.DE') return { price: 100, currency: 'EUR' };
      return { price: null, currency: null };
    });

    const probes = await getHomeOpportunities({
      marketCapMoreThan: 1_000_000_000,
      limit: 10,
      candidateLimit: 10,
    });

    const london = probes.find((p) => p.opportunity?.symbol === 'CGEO.L');
    expect(london?.evaluated).toBe(true);
    expect(london?.opportunity).toMatchObject({
      symbol: 'CGEO.L',
      price: 4000,
      currency: 'GBp',
      fairValue: 60,
      fairValueCurrency: 'GBP',
      publishable: true,
      stale: false,
    });
    // 4000 GBp = 40 GBP -> (60 - 40) / 40 = +50 %
    expect(london?.opportunity?.upside).toBeCloseTo(50, 4);

    // MISM.DE (EUR quote vs USD fair value) must never compute a bogus upside
    const mismatch = probes.find((p) => p.evaluated && p.opportunity?.symbol === 'MISM.DE');
    expect(mismatch).toBeUndefined();
    expect(probes.filter((p) => !p.evaluated)).toHaveLength(1);
  });

  it('CanonicalFairValueInline renders publishable, indicative, stale, and missing states', () => {
    const { rerender } = render(
      <CanonicalFairValueInline
        asOf="2026-11-28"
        currency="USD"
        label="Tesis publicada v3"
        publishable
        source="tesis"
        upsidePct={25.4}
        value={150}
      />,
    );
    let block = screen.getByTestId('canonical-fair-value-inline');
    expect(block).toHaveTextContent(/150/);
    expect(block).toHaveTextContent(/\+25,4\s?%/);
    expect(within(block).getByText('estimado')).toBeInTheDocument();
    expect(within(block).queryByText('fuente oficial')).not.toBeInTheDocument();
    expect(within(block).getByText('Valor justo publicable')).toBeInTheDocument();
    expect(within(block).getByText(/28 nov 2026/i)).toBeInTheDocument();

    rerender(
      <CanonicalFairValueInline
        asOf="2026-11-28"
        currency="USD"
        label="Motor de valoración (orientativo) · valor esperado"
        publishable={false}
        source="motor_orientativo"
        value={95}
        warnings={['Tope P/B aplicado']}
      />,
    );
    block = screen.getByTestId('canonical-fair-value-inline');
    expect(within(block).getByText('estimado')).toBeInTheDocument();
    expect(within(block).getByText('Valor justo orientativo')).toBeInTheDocument();
    expect(within(block).getByText('1 aviso(s)')).toBeInTheDocument();
    expect(within(block).getByText('Tope P/B aplicado')).toBeInTheDocument();

    rerender(
      <CanonicalFairValueInline
        asOf="2025-01-10"
        currency="EUR"
        label="Tesis publicada v1 (antigua)"
        publishable
        source="tesis"
        stale
        upsidePct={40}
        value={80}
      />,
    );
    expect(within(screen.getByTestId('canonical-fair-value-inline')).getByText('Desactualizado')).toBeInTheDocument();
    // Tesis antigua: ni esta superficie publica el margen que la fila de
    // cartera retiene para la misma cifra, aunque el llamador pase el %.
    expect(screen.getByTestId('canonical-fair-value-inline')).not.toHaveTextContent(/\+40,0\s?%/);

    rerender(
      <CanonicalFairValueInline
        asOf="2026-11-28"
        currency="USD"
        label="Tesis publicada v3"
        plausibilityWarning
        publishable
        source="tesis"
        upsidePct={300}
        value={400}
      />,
    );
    block = screen.getByTestId('canonical-fair-value-inline');
    // Publicable con aviso de banda: la cobertura de cartera lo excluye,
    // así que la fila tampoco lo presenta como firme ni con potencial.
    expect(within(block).getByText('Valor justo orientativo')).toBeInTheDocument();
    expect(block).not.toHaveTextContent(/\+300/);

    rerender(<CanonicalFairValueInline value={null} />);
    block = screen.getByTestId('canonical-fair-value-inline');
    // Sin cifra se dice una vez y en llano: ni código interno ni insignia.
    expect(block).not.toHaveTextContent('SIN_DATOS');
    expect(within(block).getAllByText('Sin datos')).toHaveLength(1);

    rerender(
      <CanonicalFairValueInline
        asOf="2026-11-28"
        currency="USD"
        locale="en"
        publishable
        source="tesis"
        value={150}
      />,
    );
    block = screen.getByTestId('canonical-fair-value-inline');
    expect(within(block).getByText('estimated')).toBeInTheDocument();
    expect(within(block).getByText('Publishable fair value')).toBeInTheDocument();
  });

  it('HoldingSignals FairValueLine shows visible asOf date and status badge', () => {
    render(
      <LocaleProvider locale="es">
        <FairValueLine
          price={100}
          priceCurrency="USD"
          signals={{
            dca: null,
            fairValues: {
              AAPL: {
                value: 140,
                source: 'tesis',
                label: 'Tesis publicada v2',
                asOf: '2026-11-20',
                currency: 'USD',
                publishable: true,
                stale: true,
              },
            },
          }}
          symbol="AAPL"
        />
      </LocaleProvider>,
    );
    const block = screen.getByTestId('canonical-fair-value-inline');
    expect(within(block).getByText('Desactualizado')).toBeInTheDocument();
    expect(within(block).getByText('estimado')).toBeInTheDocument();
    expect(within(block).queryByText('fuente oficial')).not.toBeInTheDocument();
    expect(within(block).getByText(/20 nov 2026/i)).toBeInTheDocument();
    // Tesis antigua: cifra etiquetada, sin potencial como señal.
    expect(block).not.toHaveTextContent(/\+40,0\s?%/);
  });

  it('PersonalizedOverview links to ?view=valoracion and avoids legacy bg-gray-900 surfaces', () => {
    const overviewSrc = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
    expect(overviewSrc).toContain('?view=valoracion');
    expect(overviewSrc).not.toContain('?view=valuation');
    expect(overviewSrc).not.toContain('bg-gray-900');
  });

  it('EnhancedProPicksContent removes animate-pulse on gem badge and shows upside date/provenance cue', () => {
    render(
      <LocaleProvider locale="es">
        <EnhancedProPicksContent
          generatedAt="2026-11-28T10:00:00Z"
          initialPassedCount={1}
          initialPicks={[
            {
              symbol: 'MSFT',
              company: 'MICROSOFT CORP',
              score: 88.4,
              grade: 'A',
              isStrongBuy: true,
              categoryScores: {
                value: 80,
                growth: 85,
                profitability: 92,
                cashFlow: 90,
                momentum: 75,
                debtLiquidity: 88,
              },
              reasons: [],
              confidenceReasons: [],
              confidence: 90,
              confidenceLevel: 'Alta',
              asOf: '2026-11-28',
              facts: {},
              currentPrice: 410,
              priceAsOf: '2026-11-28',
              priceCurrency: 'USD',
              upsidePotential: 22.5,
            },
          ]}
        />
      </LocaleProvider>,
    );
    const gem = screen.getByText(/Destaca en el embudo/);
    expect(gem.className).not.toContain('animate-pulse');
    expect(screen.getByText(/estimación del embudo/)).toBeInTheDocument();
  });
});
