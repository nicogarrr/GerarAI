import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('next/link', () => ({ default: ({ href, children, ...rest }: React.ComponentProps<'a'>) => <a href={href} {...rest}>{children}</a> }));

import { FairValueCard } from '@/components/research/FairValueCard';
import type { CanonicalFairValue } from '@/lib/research/fair-value';

const reading = (over: Partial<CanonicalFairValue> = {}): CanonicalFairValue => ({
  value: 407.79, source: null, label: 'Motor de valoración · valor esperado', publishable: true,
  as_of: '2026-12-04', thesis_version: null, stale: false, rule: null, reason: null, currency: 'USD', ...over,
});
const html = (r: CanonicalFairValue, locale: 'es' | 'en' = 'es') =>
  renderToStaticMarkup(<FairValueCard locale={locale} reading={r} ticker="NVDA" />);

describe('FairValueCard: el valor esperado no se confunde con el escenario Base', () => {
  it('explica que es la media ponderada y que el Base es otra cifra', () => {
    // La nota vive tras la (i): cerrada no se pinta, abierta sí (portal).
    render(<FairValueCard reading={reading()} ticker="NVDA" />);
    expect(screen.queryByTestId('fair-value-expected-note')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
    expect(screen.getByTestId('fair-value-expected-note')).toHaveTextContent('media de los escenarios bajista, base y alcista ponderada por su probabilidad');
    expect(screen.getByTestId('fair-value-expected-note')).toHaveTextContent('No es el escenario base');
  });
  it('también en inglés', () => {
    render(<FairValueCard locale="en" reading={reading()} ticker="NVDA" />);
    fireEvent.click(screen.getByRole('button', { name: /Más información|More information/ }));
    expect(screen.getByTestId('fair-value-expected-note')).toHaveTextContent('weighted by probability');
  });
  it('con la etiqueta canónica de tesis también explica el esperado', () => {
    render(<FairValueCard reading={reading({ label: 'Tesis publicada v3 · valor esperado', source: 'tesis' })} ticker="NVDA" />);
    fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
    expect(screen.getByTestId('fair-value-expected-note')).toHaveTextContent('No es el escenario base');
  });
  it('sin la etiqueta de valor esperado (escenario base) no añade la nota', () => {
    expect(html(reading({ label: 'Tesis publicada v3 · escenario base' }))).not.toContain('fair-value-expected-note');
    expect(html(reading({ label: 'Motor de valoración (orientativo) · escenario base' }))).not.toContain('fair-value-expected-note');
  });
  it('sin valor no añade la nota', () => {
    expect(html(reading({ value: null }))).not.toContain('fair-value-expected-note');
  });
});
