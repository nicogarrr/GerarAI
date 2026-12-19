import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AnalystTargetsView } from '@/components/research/AnalystTargetsView';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import type { components } from '@/lib/research/openapi.generated';

// ASTS: el backend calcula contra 30,82 y la cabecera marca 31,29.
// Objetivo 40: backend (40/30,82 - 1) = +29,8 %; cabecera (40/31,29 - 1) = +27,8 %.
const data = {
    status: 'available', currency: 'USD', consensus: { median: 40, mean: 40, low: 30, high: 50 },
    rows: [{ firm: 'Firma A', date: '2026-10-23', price_target: 40, prior_target: 35, rating: 'Buy', upside_percent: 29.8 }],
    source: 'x', source_url: null, fetched_at: 1793120400, reference_price: 30.82,
} as components['schemas']['AnalystTargets'];
const NOW = Date.UTC(2026, 11, 18, 15, 0);
const live: ExtendedQuote = { ticker: 'ASTS', price: 31.29, currency: 'USD', status: 'available', source: 'yfinance', fetched_at: NOW / 1000, timestamp: (NOW - 5 * 60_000) / 1000, session: 'regular', price_session: 'regular' };

describe('panel de analistas: un solo precio', () => {
    beforeEach(() => vi.spyOn(Date, 'now').mockReturnValue(NOW));
    afterEach(() => vi.restoreAllMocks());
    it('con cotización de cabecera, el potencial y el pie usan la cabecera', () => {
        render(<AnalystTargetsView data={data} currency="USD" headerQuote={live} />);
        const section = screen.getByTestId('analyst-targets');
        expect(section).toHaveTextContent('+27,8');
        expect(section).not.toHaveTextContent('+29,8');
        expect(section).toHaveTextContent('31,29');
        expect(section).toHaveTextContent('cotización de la cabecera');
        expect(section).not.toHaveTextContent('30,82');
        // Media del consenso con el mismo potencial/base que las filas y
        // fuente del precio base visible en el pie (hora en la etiqueta).
        expect(screen.getByTestId('analyst-consensus-upside')).toHaveTextContent('+27,8');
        expect(section).toHaveTextContent('Yahoo Finance');
    });
    it.each([
        ['2026-12-18', '+27,8', '31,29'],
        ['2027-02-30', '+29,8', '30,82'],
        ['2026-12-19', '+29,8', '30,82'],
        ['2026-11-20', '+29,8', '30,82'],
    ])('precio y variación coherentes con la fecha de sesión declarada %s', (trading_date, upside, price) => {
        render(<AnalystTargetsView data={data} currency="USD" headerQuote={{ ...live, trading_date }} />);
        const section = screen.getByTestId('analyst-targets');
        expect(section).toHaveTextContent(upside);
        expect(section).toHaveTextContent(price);
        expect(section).not.toHaveTextContent(upside === '+27,8' ? '+29,8' : '+27,8');
        expect(section).not.toHaveTextContent(price === '31,29' ? '30,82' : '31,29');
    });
    it('sin cotización de cabecera conserva el potencial y el precio de referencia del backend', () => {
        render(<AnalystTargetsView data={data} currency="USD" headerQuote={null} />);
        const section = screen.getByTestId('analyst-targets');
        expect(section).toHaveTextContent('+29,8');
        expect(section).toHaveTextContent('30,82');
        expect(section).not.toHaveTextContent('cotización de la cabecera');
    });
    it('cabecera en otra divisa que los objetivos: no se mezclan, vale el de referencia', () => {
        render(<AnalystTargetsView data={data} currency="USD" headerQuote={{ ...live, currency: 'EUR' }} />);
        const section = screen.getByTestId('analyst-targets');
        expect(section).toHaveTextContent('+29,8');
        expect(section).not.toHaveTextContent('cotización de la cabecera');
    });
    it('sin divisa de objetivos el potencial sigue siendo N/D aunque haya cabecera', () => {
        render(<AnalystTargetsView data={{ ...data, currency: null }} currency="USD" headerQuote={live} />);
        const section = screen.getByTestId('analyst-targets');
        expect(section).not.toHaveTextContent('27,8');
        expect(section).not.toHaveTextContent('29,8');
    });
});
