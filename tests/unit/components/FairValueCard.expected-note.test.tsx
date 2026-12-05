import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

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
    const out = html(reading());
    expect(out).toContain('fair-value-expected-note');
    expect(out).toContain('media de los escenarios Bear, Base y Bull ponderada por su probabilidad');
    expect(out).toContain('No es el escenario Base');
  });
  it('también en inglés', () => {
    expect(html(reading(), 'en')).toContain('weighted by probability');
  });
  it('sin la etiqueta de valor esperado (tesis publicada) no añade la nota', () => {
    expect(html(reading({ label: 'Tesis publicada v3' }))).not.toContain('fair-value-expected-note');
  });
  it('sin valor no añade la nota', () => {
    expect(html(reading({ value: null }))).not.toContain('fair-value-expected-note');
  });
});
