import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MoatRankingTable } from '@/components/research/MoatRankingTable';
import type { ResearchMoatRanking } from '@/lib/actions/research.actions';
import { createTranslator } from '@/lib/i18n/translate';

const ti = createTranslator('es');

const entry = (over: Record<string, unknown> = {}) => ({
  ticker: 'ACME',
  name: 'Acme Corp',
  sector: 'Tech',
  country: null,
  market_structure: { structure: 'oligopoly', label: 'Oligopolio' },
  assessed_categories: 3,
  score_versions: ['MOAT_EVIDENCE_V2'],
  current_policy_only: true,
  ...over,
});

const ranking = (over: Partial<ResearchMoatRanking> = {}): ResearchMoatRanking => ({
  method: 'MOAT_RANKING_V1',
  basis: 'fixture basis',
  filters: { sector: null, min_confidence: null },
  evaluated: [entry({ aggregate: 67, evaluated_categories: 2 }) as ResearchMoatRanking['evaluated'][0]],
  not_evaluable: [
    entry({ ticker: 'ZERO', name: 'Zero Corp', reason: 'Sin categorías con evidencia evaluable persistida.' }) as ResearchMoatRanking['not_evaluable'][0],
  ],
  ...over,
});

describe('MoatRankingTable', () => {
  it('pinta el agregado real de las evaluadas', () => {
    render(<MoatRankingTable ranking={ranking()} ti={ti} />);
    const row = screen.getByTestId('moat-ranking-evaluated-ACME');
    expect(within(row).getByText('67/100')).toBeTruthy();
    expect(within(row).getByText('2/3')).toBeTruthy();
    expect(within(row).getByText('Oligopolio')).toBeTruthy();
  });

  it('la empresa sin categorías evaluables muestra "no evaluable", NUNCA un 0', () => {
    // Mutante: pintar aggregate=0 o "0/100" en la seccion no evaluable -> rojo.
    render(<MoatRankingTable ranking={ranking()} ti={ti} />);
    const item = screen.getByTestId('moat-ranking-not-evaluable-ZERO');
    expect(within(item).getByText('no evaluable')).toBeTruthy();
    expect(within(item).queryByText(/0\/100/)).toBeNull();
    expect(within(item).queryByText(/^0$/)).toBeNull();
    expect(within(item).getByText(/Sin categorías con evidencia evaluable/)).toBeTruthy();
  });

  it('preserva el nombre de un método no catalogado sin consultarlo como clave', () => {
    render(<MoatRankingTable ranking={ranking({ method: 'toString' })} ti={ti} />);
    expect(screen.getByText(/toString/)).toBeInTheDocument();
  });

  it('declara el metodo del ranking con etiqueta legible, nunca el identificador interno', () => {
    render(<MoatRankingTable ranking={ranking()} ti={ti} />);
    expect(screen.getByText(/Ranking de fosos, versión 1/)).toBeTruthy();
    expect(screen.queryByText(/MOAT_RANKING_V1/)).toBeNull();
  });
});


it('en móvil muestra Política a petición, mantiene las columnas fijas y no guarda la selección', () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  const writePrefs = vi.spyOn(Storage.prototype, 'setItem');
  try {
    const mounted = render(<MoatRankingTable ranking={ranking()} ti={ti} />);
    fireEvent.click(screen.getByText(ti('ui.colToggle.button')));
    const view = screen.getByText(ti('ui.colToggle.button')).closest('[data-moat-columns]');
    const policy = screen.getByRole('checkbox', { name: 'Política' });
    expect(policy).not.toBeChecked();
    expect(view).toHaveAttribute('data-moat-policy-default');
    fireEvent.click(policy);
    expect(policy).toBeChecked();
    expect(view).not.toHaveAttribute('data-moat-policy-default');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Estructura de mercado' }));
    expect(view).toHaveAttribute('data-hide-moat-structure');
    expect(within(screen.getByTestId('moat-ranking-evaluated-ACME')).getByText('67/100')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: ti('ui.colToggle.reset') }));
    expect(policy).not.toBeChecked();
    expect(view).not.toHaveAttribute('data-hide-moat-structure');
    expect(view).toHaveAttribute('data-moat-policy-default');
    expect(writePrefs).not.toHaveBeenCalled();
    mounted.unmount();
    render(<MoatRankingTable ranking={ranking()} ti={ti} />);
    fireEvent.click(screen.getByText(ti('ui.colToggle.button')));
    expect(screen.getByRole('checkbox', { name: 'Política' })).not.toBeChecked();
  } finally {
    writePrefs.mockRestore();
    vi.unstubAllGlobals();
  }
});
