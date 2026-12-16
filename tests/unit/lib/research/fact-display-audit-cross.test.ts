import { describe, expect, it } from 'vitest';
import { factBalanceNotice, factCrossAudit, factDisplayAudit } from '@/lib/research/fact-display-audit';

const fact = (metric: string, value: string, unit: string, period: string, fiscal_year: number) =>
  ({ metric, value, unit, period, fiscal_year });

// Casos por tipo de empresa, sin lógica por ticker: pre-revenue (USD),
// plataforma (USD), madura (USD) y europea ESEF (EUR).
const FOSSIL_CASES = [
  { label: 'pre-revenue', currency: 'USD', income: '-13270000', shares: '300000000' },
  { label: 'plataforma', currency: 'USD', income: '-50000000', shares: '2100000000' },
  { label: 'europea ESEF', currency: 'EUR', income: '-8000000', shares: '400000000' },
];

describe('BPA fósil y balance que no cuadra (general)', () => {
  it.each(FOSSIL_CASES)(
    'cuarentena el último BPA si las acciones implícitas quedan lejos del recuento ($label)',
    ({ currency, income, shares }) => {
      const eps = fact('eps_diluted', '-1', `${currency}/share`, '2025-12-31:FY', 2025);
      const facts = [
        eps,
        fact('net_income', income, currency, '2025-12-31:FY', 2025),
        fact('shares_diluted', shares, 'shares', '2025-12-31:FY', 2025),
      ];
      expect(factCrossAudit(eps, facts)).toContain('BPA pendiente de auditoría');
    },
  );

  it('no cuarentena una madura con BPA y recuento coherentes', () => {
    const eps = fact('eps_diluted', '10', 'USD/share', '2025-12-31:FY', 2025);
    const facts = [
      eps,
      fact('net_income', '75000000000', 'USD', '2025-12-31:FY', 2025),
      fact('shares_diluted', '7400000000', 'shares', '2025-12-31:FY', 2025),
    ];
    expect(factCrossAudit(eps, facts)).toBeNull();
  });

  it('no cuarentena un BPA histórico con el recuento de su época', () => {
    const oldEps = fact('eps_diluted', '-1', 'USD/share', '2019-12-31:FY', 2019);
    const facts = [
      oldEps,
      fact('eps_diluted', '-0.5', 'USD/share', '2025-12-31:FY', 2025),
      fact('net_income', '-13270000', 'USD', '2019-12-31:FY', 2019),
      fact('shares_diluted', '300000000', 'shares', '2025-12-31:FY', 2025),
    ];
    expect(factCrossAudit(oldEps, facts)).toBeNull();
  });

  it('cuarentena un BPA de millones por acción en cualquier empresa y divisa', () => {
    for (const [ticker, unit] of [['AAAA', 'USD/share'], ['BBBB', 'EUR/share']] as const) {
      expect(factDisplayAudit(ticker, fact('eps_diluted', '17600000', unit, '2020-03-31:Q1', 2020)))
        .toContain('sin linaje de filing');
    }
  });

  it.each([
    { label: 'USD', currency: 'USD' },
    { label: 'europea ESEF en EUR', currency: 'EUR' },
  ])('avisa si el activo no cuadra con pasivo + patrimonio ($label)', ({ currency }) => {
    const assets = fact('total_assets', '1000', currency, '2019-12-31:FY', 2019);
    const facts = [
      assets,
      fact('total_liabilities', '400', currency, '2019-12-31:FY', 2019),
      fact('total_equity', '400', currency, '2019-12-31:FY', 2019),
    ];
    expect(factBalanceNotice(assets, facts)).toContain('no cuadra');
  });

  it('sin aviso si el balance cuadra dentro del redondeo', () => {
    const assets = fact('total_assets', '1000', 'USD', '2019-12-31:FY', 2019);
    const facts = [
      assets,
      fact('total_liabilities', '600', 'USD', '2019-12-31:FY', 2019),
      fact('total_equity', '395', 'USD', '2019-12-31:FY', 2019),
    ];
    expect(factBalanceNotice(assets, facts)).toBeNull();
  });
});

it.each([
  ['USD', '300000000'],
  ['million shares', '300'],
  ['shares', '-300000000'],
  ['shares', ''],
])('does not infer an EPS mismatch from an invalid share count (%s, %s)', (unit, value) => {
  const eps = fact('eps', '-1', 'USD/share', '2025-12-31:FY', 2025);
  const rows = [
    eps,
    fact('net_income', '-13270000', 'USD', eps.period, 2025),
    fact('shares_outstanding', value, unit, eps.period, 2025),
  ];
  expect(factCrossAudit(eps, rows)).toBeNull();
});

it('matches the comparable net income even if a different currency appears first', () => {
  const eps = fact('eps_diluted', '1', 'EUR/share', '2025-12-31:FY', 2025);
  const rows = [
    eps,
    fact('net_income', '1120000', 'USD', eps.period, 2025),
    fact('net_income', '1000000', 'EUR', eps.period, 2025),
    fact('shares_diluted', '300000000', 'shares', eps.period, 2025),
  ];
  expect(factCrossAudit(eps, rows, 'en')).toMatch(/EPS pending audit/);
  expect(factCrossAudit(eps, rows.slice().reverse(), 'en')).toMatch(/EPS pending audit/);
});

it('does not mistake an empty balance input for a reported zero', () => {
  const assets = fact('total_assets', '1000', 'EUR', '2025-12-31:FY', 2025);
  const equity = fact('total_equity', '450', 'EUR', assets.period, 2025);
  const liabilities = fact('total_liabilities', '  ', 'EUR', assets.period, 2025);
  expect(factBalanceNotice(assets, [assets, equity, liabilities])).toBeNull();
  expect(factBalanceNotice(assets, [assets, equity, { ...liabilities, value: '0' }], 'en')).toContain('55%');
});

it('prefers the matching share series and never substitutes an older share count', () => {
  const eps = fact('eps_diluted', '1', 'USD/share', '2025-12-31:FY', 2025);
  const income = fact('net_income', '1000000', 'USD', eps.period, 2025);
  const diluted = fact('shares_diluted', '1000000', 'shares', eps.period, 2025);
  const outstanding = fact('shares_outstanding', '10000000', 'shares', eps.period, 2025);
  expect(factCrossAudit(eps, [eps, income, outstanding, diluted])).toBeNull();
  const newer = fact('shares_diluted', '500', 'million shares', '2026-03-31:Q1', 2026);
  expect(factCrossAudit(eps, [eps, income, outstanding, newer])).toBeNull();
});
