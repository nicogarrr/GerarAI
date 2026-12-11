import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ValuationVerdictBanner } from '@/components/research/ValuationVerdictBanner';
import type { CanonicalFairValue } from '@/lib/research/fair-value';

const base: CanonicalFairValue = {
  value: 200,
  source: 'motor',
  label: 'Motor de valoración',
  publishable: true,
  as_of: '2026-11-20',
  thesis_version: null,
  stale: false,
  rule: 'motor_publicable',
  reason: null,
  currency: 'USD',
};

describe('ValuationVerdictBanner', () => {
  it('barata: precio un 20 % por debajo del valor estimado, con porqué y aviso', () => {
    render(<ValuationVerdictBanner currency="USD" price={160} reading={base} ticker="TEST" />);
    const banner = screen.getByTestId('valuation-verdict-banner');
    expect(banner).toHaveTextContent('Veredicto de valoración');
    expect(banner).toHaveTextContent('Barata');
    expect(banner).toHaveTextContent('160,00 US$');
    expect(banner).toHaveTextContent('200,00 US$');
    expect(banner).toHaveTextContent(/25,0\s?%/);
    expect(banner).toHaveTextContent('por debajo de su valor estimado');
    expect(banner).toHaveTextContent('modelo propio de GerarAI');
    expect(banner).toHaveTextContent('no es un consenso de analistas');
    expect(banner).toHaveTextContent('Investigación, no asesoramiento financiero.');
  });

  it('cara: precio por encima del valor estimado', () => {
    render(<ValuationVerdictBanner currency="USD" price={250} reading={base} ticker="TEST" />);
    expect(screen.getByTestId('valuation-verdict-banner')).toHaveTextContent('Cara');
    expect(screen.getByTestId('valuation-verdict-banner')).toHaveTextContent('por encima de su valor estimado');
  });

  it('razonable: precio cerca del valor estimado', () => {
    render(<ValuationVerdictBanner currency="USD" price={195} reading={base} ticker="TEST" />);
    expect(screen.getByTestId('valuation-verdict-banner')).toHaveTextContent('Razonable');
  });

  it('sin datos: dice por qué en lenguaje claro en vez de dejar la ficha vacía', () => {
    render(
      <ValuationVerdictBanner
        currency="USD"
        price={160}
        reading={{ ...base, value: null, reason: 'FMP no cubre fuera de US' }}
        ticker="TEST"
      />,
    );
    const banner = screen.getByTestId('valuation-verdict-banner');
    expect(banner).toHaveTextContent('Sin veredicto');
    expect(banner).toHaveTextContent('Aún no podemos valorar esta empresa');
    expect(banner).toHaveTextContent('FMP no cubre fuera de US');
  });

  it('sin lectura del valor justo no pinta nada', () => {
    const { container } = render(<ValuationVerdictBanner currency="USD" price={160} reading={null} ticker="TEST" />);
    expect(container).toBeEmptyDOMElement();
  });
});
