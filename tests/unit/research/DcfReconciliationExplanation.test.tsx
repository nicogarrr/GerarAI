import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DcfReconciliationExplanation } from '@/components/research/DcfReconciliationExplanation';
import { dcfReconciliationView } from '@/lib/research/valuation-display';

const wire = (official: number, difference: unknown, bear: unknown, base: unknown, bull: unknown) => ({
  engine: 'standard_dcf', why_base_differs: 'RAW FOREIGN REASON',
  display: { official_fair_value: official, difference_from_base: difference, base_value: 100,
    currency: 'USD', share_basis: 'adr', weighted_scenarios: { bear, base, bull } },
});
const item = (value: number, weight: number) => ({ value, weight });

describe('DCF reconciliation explanation using verified display amounts', () => {
  it('renders $5 above base and the reconciled weights in English', () => {
    const view = dcfReconciliationView(wire(105, 5, item(60, .25), item(100, .5), item(160, .25)))!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    expect(screen.getByText(/\$5.*above the base scenario/)).toBeInTheDocument();
    expect(screen.getByText(/bear 25.*×.*\$60.*base 50.*×.*\$100.*bull 25.*×.*\$160/)).toBeInTheDocument();
    expect(screen.queryByText('RAW FOREIGN REASON')).not.toBeInTheDocument();
  });
  it('renders the direction below base and omits inconsistent weights in Spanish', () => {
    const view = dcfReconciliationView(wire(95, -5, item(60, .25), item(100, .5), item(160, .25)))!;
    render(<DcfReconciliationExplanation view={view} locale="es" />);
    expect(screen.getByText(/5.*por debajo del escenario base/)).toBeInTheDocument();
    expect(screen.queryByText(/Desglose aproximado/)).not.toBeInTheDocument();
  });
  it('does not make up a difference or break down partial weights', () => {
    const view = dcfReconciliationView(wire(95, null, item(60, .25), item(100, .5), null))!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    expect(screen.getByText(/weights scenarios by probability/)).toBeInTheDocument();
    expect(screen.queryByText(/below the base scenario|Approximate breakdown|\$/)).not.toBeInTheDocument();
  });
  it('preserves the equality explanation without printing a zero difference', () => {
    const view = dcfReconciliationView(wire(100, 0, item(60, .25), item(100, .5), item(140, .25)))!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    expect(screen.getByText(/matches the base scenario/)).toBeInTheDocument();
    expect(screen.queryByText(/above the base scenario|below the base scenario/)).not.toBeInTheDocument();
  });
  it('does not claim a comparison or weights when the base amount is unavailable', () => {
    const source = wire(105, 5, item(60, .25), item(100, .5), item(160, .25));
    const view = dcfReconciliationView({ ...source, display: { ...source.display, base_value: null } })!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    expect(screen.getByText(/weights scenarios by probability/)).toBeInTheDocument();
    expect(screen.queryByText(/above the base scenario|below the base scenario|matches the base scenario|Approximate breakdown/)).not.toBeInTheDocument();
  });
  it.each([
    [100.0049, 99.9951, 'same amount after rounding'],
    [100.0051, 100.0049, '$0.01 above the base scenario'],
  ])('compares displayed cards rather than rounding the raw gap (%s vs %s)', (official, base, label) => {
    const source = wire(official, official - base, null, null, null);
    const view = dcfReconciliationView({ ...source, display: { ...source.display, base_value: base } })!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    expect(screen.getByText((text) => text.includes(label))).toBeInTheDocument();
    expect(screen.queryByText(/matches the base scenario/)).not.toBeInTheDocument();
  });
  it('labels a breakdown with non-quantized weights as approximate rather than repairing the printed weights', () => {
    const view = dcfReconciliationView(wire(110, 10, item(60, 1/3), item(100, 1/3), item(170, 1/3)))!;
    render(<DcfReconciliationExplanation view={view} locale="en" />);
    const line = screen.getByText(/Approximate breakdown \(rounded for display\)/);
    expect(line.textContent?.match(/33\.33%/g)).toHaveLength(3);
    expect(line).not.toHaveTextContent('33.34%');
  });
});
