import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
    usePathname: () => '/portfolio',
}));

import PortfolioXray from '@/components/portfolio/PortfolioXray';
import { LocaleProvider } from '@/lib/i18n/client';
import { xrayFindings, type PortfolioXray as PortfolioXrayData } from '@/lib/portfolio/xray-display';

const xray: PortfolioXrayData = {
    enabled: true,
    as_of: '2026-12-14',
    base_currency: 'EUR',
    rules: [
        { id: 'posicion_unica', status: 'aviso', severity: 'medium', subject: 'AAA', subjects: ['AAA'], value: 0.35, threshold: 0.2, unit: 'ratio' },
        { id: 'precio_obsoleto', status: 'aviso', severity: 'high', subject: 'AAA', subjects: ['AAA', 'BBB'], value: 45, threshold: 7, unit: 'days' },
        { id: 'sector_unico', status: 'ok', severity: 'none', subject: 'Technology', subjects: ['Technology'], value: 0.4, threshold: 0.5, unit: 'ratio' },
        { id: 'efectivo_ocioso', status: 'sin_datos', severity: 'none', subject: null, subjects: [], value: null, threshold: 0.2, unit: 'ratio' },
    ],
};

describe('PortfolioXray', () => {
    it('solo hallazgos, alta severidad primero, sin N/D', () => {
        expect(xrayFindings(xray).map((rule) => rule.id)).toEqual(['precio_obsoleto', 'posicion_unica']);
        expect(xrayFindings({ ...xray, enabled: false })).toEqual([]);
        expect(xrayFindings(null)).toEqual([]);
    });

    it('una línea por hallazgo con severidad, valor y umbral (es)', () => {
        render(<LocaleProvider locale="es"><PortfolioXray locale="es" xray={xray} /></LocaleProvider>);
        expect(screen.getByTestId('portfolio-xray')).toBeTruthy();
        expect(screen.getByText(/Precio de AAA de hace 45 días \(umbral 7 días\)/)).toBeTruthy();
        expect(screen.getByText(/AAA pesa 35,0 % de la cartera \(umbral 20,0 %\)/)).toBeTruthy();
        expect(screen.queryByText(/N\/D/)).toBeNull();
    });

    it('misma tarjeta en Alertas con enlace a Cartera (en)', () => {
        render(<LocaleProvider locale="en"><PortfolioXray locale="en" xray={xray} variant="alerts" /></LocaleProvider>);
        expect(screen.getByText(/AAA price is 45 days old \(threshold 7 days\)/)).toBeTruthy();
        expect(screen.getByRole('link', { name: /Open portfolio/ })).toBeTruthy();
    });

    it('sin hallazgos no pinta nada', () => {
        const { container } = render(
            <LocaleProvider locale="es">
                <PortfolioXray locale="es" xray={{ ...xray, rules: xray.rules.filter((rule) => rule.status !== 'aviso') }} />
            </LocaleProvider>,
        );
        expect(container.querySelector('[data-testid="portfolio-xray"]')).toBeNull();
    });
});
