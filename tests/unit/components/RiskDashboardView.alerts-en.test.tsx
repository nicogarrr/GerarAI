import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/risk.actions', () => ({ getRiskDashboard: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import RiskDashboardView from '@/components/risk/RiskDashboardView';
import { LocaleProvider } from '@/lib/i18n/client';

// Frases reales de las alertas (valuation/portfolio_risk.py, leídas del .py):
// cada f-string se rellena en orden con los valores dados.
const PY = readFileSync('data-engine/app/valuation/portfolio_risk.py', 'utf8');
const fstring = (re: RegExp, ...values: string[]): string => {
    const m = re.exec(PY);
    if (!m) throw new Error(`no encontrado en portfolio_risk.py: ${re}`);
    let i = 0;
    return m[1].replace(/\{[^}]+\}/g, () => values[i++]);
};
const concentration = (ticker: string, net = '', short = '') =>
    fstring(/"message": f"(\{position\['ticker'\]\} supera el 20[^"]+)"/, ticker, net, short);
const OVER_20 = concentration('ASTS');
const LONG_NET = concentration('LONG', ': es el 75,0 % de tu patrimonio neto');
const SHORT_NET = concentration('SHORT', ': es el 35,0 % de tu patrimonio neto', ' (posición corta)');
const SHORT_WITHOUT_NET = concentration('BARE', '', ' (posición corta)');
const MARGIN_DEBT = PY.match(/"message": "(Hay deuda de margen[^"]+)"/)?.[1] ?? '';
const PRE_FCF = fstring(/"message": f"(\{position\['ticker'\]\} es pre-FCF[^"]+)"/, 'RKLB', '');
const NET_CASH = fstring(/message = f"(El saldo neto de caja[^"]+)"/, 'EUR') + fstring(/message \+= f"([^"]+)"/, 'USD (-1,250.00)');
const CASH = fstring(/message = f"(El saldo de caja en [^"]+)"/, 'USD');

const dashboard = {
    status: 'ok', base_currency: 'EUR', total_value: 10000, equity_value: 9000, top_1_weight: 0.25, top_5_weight: 0.8,
    weight_basis: 'gross_equity', cash: { EUR: -200 }, sector_exposure: {}, factor_exposure: {},
    positions: [{ ticker: 'ASTS', name: 'AST SpaceMobile', sector: 'Technology', market_value: 2500, weight: 0.25 }],
    alerts: [
        { ticker: 'ASTS', severity: 'high', message: OVER_20, metric_value: 0.25, threshold: 0.2 },
        { ticker: 'LONG', severity: 'high', message: LONG_NET, metric_value: 0.75, threshold: 0.2 },
        { ticker: 'SHORT', severity: 'high', message: SHORT_NET, metric_value: -0.35, threshold: 0.2 },
        { ticker: 'BARE', severity: 'high', message: SHORT_WITHOUT_NET, metric_value: -0.318, threshold: 0.2 },
        { ticker: null, severity: 'high', message: MARGIN_DEBT, metric_value: 30, threshold: 0 },
        { ticker: 'RKLB', severity: 'medium', message: PRE_FCF, metric_value: 0.12, threshold: 0.1 },
        { ticker: null, severity: 'high', message: NET_CASH, metric_value: -200, threshold: 0 },
        { ticker: null, severity: 'high', message: CASH, metric_value: -50, threshold: 0 },
    ],
};

const renderIn = (locale: 'es' | 'en') =>
    render(<LocaleProvider locale={locale}><RiskDashboardView initialDashboard={dashboard as never} /></LocaleProvider>);

describe('RiskDashboardView: alertas del backend en inglés', () => {
    it('las frases de prueba son las del backend', () => {
        expect(OVER_20).toBe('ASTS supera el 20 % de peso en la cartera');
        expect(NET_CASH).toBe('El saldo neto de caja, convertido a EUR, es negativo (saldo negativo en USD (-1,250.00))');
    });
    it('en inglés cada alerta sale en inglés', () => {
        const { container } = renderIn('en');
        expect(screen.getByText('ASTS is more than 20% of the portfolio')).toBeInTheDocument();
        expect(screen.getByText('RKLB is pre-FCF and more than 10% of the portfolio')).toBeInTheDocument();
        expect(screen.getByText('The net cash balance, converted to EUR, is negative (negative balance in USD (-1,250.00))')).toBeInTheDocument();
        expect(screen.getByText('The USD cash balance is negative')).toBeInTheDocument();
        for (const es of [OVER_20, PRE_FCF, NET_CASH, CASH]) expect(container.textContent).not.toContain(es);
    });
    it('conserva la posición corta y el porcentaje sobre neto solo donde existen (EN)', () => {
        renderIn('en');
        expect(screen.getByText('LONG is more than 20% of the portfolio: it is 75.0% of your net worth')).toBeInTheDocument();
        expect(screen.getByText('SHORT is more than 20% of the portfolio: it is 35.0% of your net worth (short position)')).toBeInTheDocument();
        expect(screen.getByText('BARE is more than 20% of the portfolio (short position)')).toBeInTheDocument();
    });
    it.each([
        ['en', 'There is margin debt even though the net cash balance is not negative',
            'Positive balances can offset debit balances when calculating net cash, but they do not clear the margin debt.', 'The cash in this currency is negative'],
        ['es', MARGIN_DEBT, 'Los saldos a favor pueden compensar los saldos deudores al calcular la caja neta, pero no cancelan la deuda de margen.', 'La caja de esta divisa está en negativo'],
    ] as const)('el aviso de margen no afirma que la caja neta sea negativa (%s)', (locale, margin, explanation, negativeCash) => {
        renderIn(locale);
        const card = screen.getByText(margin).parentElement!.parentElement!;
        expect(card).toHaveTextContent(explanation);
        expect(card).not.toHaveTextContent(negativeCash);
        expect(screen.getAllByText((text) => text.startsWith(negativeCash)).length).toBeGreaterThan(0);
    });
    it('en castellano se pinta la frase del backend tal cual', () => {
        renderIn('es');
        for (const es of [OVER_20, PRE_FCF, CASH, LONG_NET, SHORT_NET, SHORT_WITHOUT_NET, MARGIN_DEBT]) expect(screen.getByText(es)).toBeInTheDocument();
        expect(screen.getByText('El saldo neto de caja, convertido a EUR, es negativo (saldo negativo en USD (-1.250,00))')).toBeInTheDocument();
    });
});
