import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DebtLeasesPanel } from '@/components/research/DebtLeasesPanel';
import type { DebtLeasesResponse } from '@/lib/research/debt-leases';

const fixture: DebtLeasesResponse = {
  ticker: 'TEST', unit: 'EUR', status: 'OFICIAL', date: '2025-09-27',
  net_debt_ex_operating_leases: -22, net_debt_with_operating_leases: null,
  short_term_investments_included: false,
  parts: {
    total_debt: { value: 50, source: 'SEC', source_url: 'https://www.sec.gov/annual', reported_on: '2025-10-01' },
    cash_and_equivalents: { value: 72, source: 'ESEF', source_url: 'http://example.com/annual' },
  },
};

describe('DebtLeasesPanel', () => {
  it('keeps signed net debt, filing currency, fiscal close and filing evidence distinct', () => {
    render(<DebtLeasesPanel locale="en" data={fixture} />);
    expect(screen.getByText('-€22.00')).toBeVisible();
    expect(screen.getByText('Close 2025-09-27')).toBeVisible();
    expect(screen.getByText(/Oct 1, 2025/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'SEC' })).toHaveAttribute('href', 'https://www.sec.gov/annual');
    expect(screen.queryByRole('link', { name: 'ESEF' })).not.toBeInTheDocument();
    expect(screen.queryByText(/incl\. operating leases/)).not.toBeInTheDocument();
    expect(screen.getByText(/No short-term investments reported/)).toBeVisible();
  });

  it('shows a real zero and marks the lease-inclusive calculation partial', () => {
    render(<DebtLeasesPanel locale="en" data={{ ...fixture, net_debt_ex_operating_leases: 0, net_debt_with_operating_leases: 3, operating_leases_may_be_partial: true }} />);
    expect(screen.getByText('€0.00')).toBeVisible();
    expect(screen.getByText(/incl\. operating leases/)).toHaveTextContent('€3.00');
    expect(screen.getByText(/lease liability may be partial/)).toBeVisible();
  });

  it('keeps an incomplete close distinct from an official number', () => {
    render(<DebtLeasesPanel data={{ ...fixture, status: 'SIN_DATOS', reason: 'sin_caja_del_mismo_cierre' }} />);
    expect(screen.getByText(/27\/09\/2025/)).toBeVisible();
    expect(screen.getByText(/caja del mismo cierre/i)).toBeVisible();
    expect(screen.queryByText('OFICIAL')).not.toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
