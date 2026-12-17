import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ShareholderIrrPanel } from '@/components/research/ShareholderIrrPanel';
import type { ShareholderIrrResponse } from '@/lib/research/shareholder-irr';

// Forma UBER (auditoría 15-dic-2026): ponderado TIR muy por debajo del
// canónico DCF. Sin hardcode por ticker: cifras sintéticas de la misma forma.
const irrData: ShareholderIrrResponse = {
  status: 'ok',
  ticker: 'SYN',
  weighted_value_per_share: 50,
  value_per_share: { bear: 20, base: 50, bull: 80 },
  probabilities: { choice: 'uniforme', values: { bear: 1 / 3, base: 1 / 3, bull: 1 / 3 } },
  base_irr_10: 0.08,
  discount_rate: 0.1,
  starting_point: { currency: 'USD', share_basis: 'ordinary_share' },
};

describe('ShareholderIrrPanel reconciliación entre motores', () => {
  it.each([
    ['es', 'USD', 'ordinary_share', /Importes del motor TIR: USD · Por acción ordinaria/],
    ['en', 'GBP', 'adr', /IRR engine amounts: GBP · Per ADR/],
    ['es', 'GBp', 'ordinary_share', /Importes del motor TIR: GBp · Por acción ordinaria/],
    ['en', null, 'adr', /currency unverified · Per ADR/],
    ['es', 'EUR', null, /EUR · tipo de acción sin confirmar/],
    ['en', 'XXX', null, /currency unverified · share type unverified/],
    ['en', 'ZZZ', null, /currency unverified · share type unverified/],
    ['en', 'CNH', 'ordinary_share', /CNH · Per ordinary share/],
    ['es', 'ZAc', 'adr', /ZAc · Por ADR/],
  ] as const)('declara las unidades sin inferirlas (%s, %s, %s)', (locale, currency, share_basis, expected) => {
    render(<ShareholderIrrPanel data={{ ...irrData, starting_point: { currency, share_basis } }} locale={locale} />);
    expect(screen.getByTestId('irr-amount-units')).toHaveTextContent(expected);
    const title = screen.getByTestId('irr-weighted-title');
    if (share_basis === 'adr') expect(title).toHaveTextContent(locale === 'es' ? 'por ADR' : 'per ADR');
    else if (share_basis === 'ordinary_share') expect(title).toHaveTextContent(locale === 'es' ? 'por acción' : 'per share');
    else {
      expect(title).toHaveTextContent(locale === 'es' ? 'por acción (motor TIR; tipo de acción sin confirmar)' : 'per share (IRR engine; share type unverified)');
      expect(title).not.toHaveTextContent(/ordinary share|acción ordinaria|per ADR|por ADR/i);
    }
  });

  it('no compara dos cifras de la misma divisa no reconocida', () => {
    render(<ShareholderIrrPanel
      data={{ ...irrData, starting_point: { currency: 'ZZZ', share_basis: 'ordinary_share' } }}
      canonicalFairValue={{ publishable: true, value: 55, currency: 'ZZZ', share_basis: 'ordinary_share' }}
    />);
    expect(screen.queryByTestId('irr-cross-engine-reconciliation')).toBeNull();
  });

  it('no introduce una unidad en una lectura que no muestra importes', () => {
    render(<ShareholderIrrPanel data={{ status: 'ok', ticker: 'SYN' }} />);
    expect(screen.queryByTestId('irr-amount-units')).not.toBeInTheDocument();
  });

  it('declara conflicto frente al canónico y que manda el canónico', () => {
    render(<ShareholderIrrPanel data={irrData} canonicalFairValue={{ publishable: true, value: 160.54, currency: 'USD', share_basis: 'ordinary_share' }} />);
    const note = screen.getByTestId('irr-cross-engine-reconciliation');
    expect(note).toHaveAttribute('data-state', 'conflict');
    expect(note.textContent).toContain('160,54');
    expect(note.textContent).toContain('manda el canónico');
    expect(screen.getByTestId('irr-weighted-note').textContent).toContain('valor justo oficial');
  });

  it('probabilidades uniformes se pintan enteras y suman 100', () => {
    render(<ShareholderIrrPanel data={irrData} canonicalFairValue={{ publishable: true, value: 55, currency: 'USD', share_basis: 'ordinary_share' }} />);
    expect(screen.getByTestId('irr-cross-engine-reconciliation')).toHaveAttribute('data-state', 'aligned');
    const pcts = [...document.body.textContent!.matchAll(/Probabilidad (\d+) %/g)].map((m) => Number(m[1]));
    expect(pcts).toHaveLength(3);
    expect(pcts.reduce((a, b) => a + b, 0)).toBe(100);
  });

  it('probabilidades que no ponderan el publicado no se pintan', () => {
    // Corrida antigua: probabilidades de otro modelo junto a estos valores.
    const stale: ShareholderIrrResponse = {
      ...irrData,
      probabilities: { choice: 'simetrico', values: { bear: 0.28, base: 0.53, bull: 0.19 } },
      weighted_value_per_share: 160.54,
    };
    render(<ShareholderIrrPanel data={stale} canonicalFairValue={{ publishable: true, value: 160.54, currency: 'USD', share_basis: 'ordinary_share' }} />);
    expect(document.body.textContent).not.toContain('Probabilidad ');
  });

  it.each(['irr', 'canonical'] as const)('sin divisa confirmada (%s), no compara', (missing) => {
    render(<ShareholderIrrPanel
      data={missing === 'irr' ? { ...irrData, starting_point: null } : irrData}
      canonicalFairValue={{ publishable: true, value: 55, currency: missing === 'canonical' ? null : 'USD', share_basis: 'ordinary_share' }}
    />);
    expect(screen.queryByTestId('irr-cross-engine-reconciliation')).toBeNull();
  });

  it.each([
    ['adr', 'adr', true],
    ['adr', 'ordinary_share', false],
    ['ordinary_share', 'adr', false],
    [null, 'ordinary_share', false],
    ['ordinary_share', null, false],
    [null, null, false],
  ] as const)('TIR %s / canónico %s: solo compara unidades confirmadas e iguales', (irr, canonical, expected) => {
    render(<ShareholderIrrPanel
      data={{ ...irrData, starting_point: { currency: 'USD', share_basis: irr } }}
      canonicalFairValue={{ publishable: true, value: 55, currency: 'USD', share_basis: canonical }}
    />);
    expect(Boolean(screen.queryByTestId('irr-cross-engine-reconciliation'))).toBe(expected);
  });

  it('otra divisa (ESEF en EUR frente a motor en USD): sin comparación inventada', () => {
    render(<ShareholderIrrPanel data={irrData} canonicalFairValue={{ publishable: true, value: 140, currency: 'EUR', share_basis: 'ordinary_share' }} />);
    expect(screen.queryByTestId('irr-cross-engine-reconciliation')).toBeNull();
  });
  it('TIR con entrada y terminal visibles; sin base, TIR N/D', () => {
    const withBasis: ShareholderIrrResponse = {
      ...irrData,
      base_irr_10: 0.209,
      starting_point: { price: 100, currency: 'USD', share_basis: 'ordinary_share' },
      scenarios: { base: { horizons: { '10': { exit_price: 663.4, irr: 0.209 } } } },
    };
    const { unmount } = render(<ShareholderIrrPanel data={withBasis} />);
    const basis = screen.getByTestId('irr-basis');
    expect(basis.textContent).toContain('entrada 100,00');
    expect(basis.textContent).toContain('terminal 663,40');
    expect(basis.textContent).toContain('20,90');
    unmount();
    // Misma TIR en el payload pero sin entrada/terminal: no se pinta huérfana.
    render(<ShareholderIrrPanel data={{ ...irrData, base_irr_10: 0.209 }} />);
    expect(screen.getByTestId('irr-basis').textContent).not.toContain('20,90');
    expect(screen.getByTestId('irr-basis').textContent).toContain('N/D');
  });
});
