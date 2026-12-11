import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ValuationPriceScenarioCards } from '@/components/research/ValuationPriceScenarioCards';

const date = '2024-10-09';
const units = { currency: 'USD', share_basis: 'adr', scenarios: { bear: 85, base: 100, bull: null } };

describe('verified price and scenario cards', () => {
  it('formats each amount in its own proven currency, not the catalog or another amount’s currency', () => {
    render(<ValuationPriceScenarioCards price={50} trace={{ price_status: 'ok', price_as_of: date, price_currency: 'GBP', valuation_units: units }} locale="en" />);
    expect(screen.getByTestId('model-price')).toHaveTextContent(/Oct.*2024.*£50/);
    expect(screen.getByTestId('scenario-base')).toHaveTextContent(/\$100.*Per ADR/);
    expect(screen.getByTestId('scenario-bull')).toHaveTextContent('N/A');
    expect(screen.getByTestId('scenario-base')).not.toHaveTextContent('£');
  });
  it('shows N/D rather than inventing a currency, a date or fallback scenario values', () => {
    render(<ValuationPriceScenarioCards price={50} trace={{ price_status: 'ok', price_as_of: '2026-02-30', price_currency: 'GBP', valuation_units: { ...units, currency: null } }} locale="es" />);
    for (const id of ['model-price', 'scenario-bear', 'scenario-base', 'scenario-bull']) expect(screen.getByTestId(id)).toHaveTextContent('N/D');
    expect(screen.queryByText(/£50|85|100/)).not.toBeInTheDocument();
  });
});
