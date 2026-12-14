import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    locale: 'es',
    summary: null as unknown,
    authError: false,
}));

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }), headers: async () => new Headers() }));
vi.mock('next/link', () => ({
    default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a>,
}));
vi.mock('@/lib/auth/require-user', () => ({
    requireAuthenticatedUser: async () => {
        if (mocks.authError) {
            const { AuthenticationError } = await import('@/lib/types/errors');
            throw new AuthenticationError('User not authenticated');
        }
        return { id: 'user-1', username: null };
    },
}));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    getPortfolioSummary: async () => mocks.summary,
}));

import { PortfolioOptionsPanel } from '@/components/options/PortfolioOptionsPanel';
import { StrategiesGuide } from '@/components/options/StrategiesGuide';

const holding = (overrides: Record<string, unknown> = {}) => ({
    symbol: 'ACME',
    quantity: 250,
    avgPrice: 80,
    currentPrice: 100,
    valuationHold: null,
    costReviewMessage: null,
    quoteMissing: false,
    valueMissing: false,
    value: 25000,
    gain: 5000,
    gainPercent: 25,
    nativeCurrency: 'USD',
    asOf: '2026-12-11',
    ...overrides,
});

describe('guía de estrategias', () => {
    it('cada estrategia enseña su riesgo máximo en español, sin promesas', async () => {
        mocks.locale = 'es';
        render(await StrategiesGuide());
        expect(screen.getAllByText(/Riesgo máximo/)).toHaveLength(6);
        expect(screen.getByRole('heading', { name: /Iron condor/ })).toBeTruthy();
        expect(screen.getByText(/no una recomendación para tu caso ni una promesa de rentabilidad/)).toBeTruthy();
        expect(screen.getAllByText(/asignación anticipada|te asignan/)[0]).toBeTruthy();
    });

    it('la misma guía sale en inglés con el riesgo máximo visible', async () => {
        mocks.locale = 'en';
        render(await StrategiesGuide());
        expect(screen.getAllByText(/Maximum risk/)).toHaveLength(6);
        expect(screen.getByRole('heading', { name: /Protective put/ })).toBeTruthy();
        expect(screen.getByText(/not a recommendation for your situation/)).toBeTruthy();
    });
});

describe('panel conectado a cartera', () => {
    it('con posición real usa sus cifras y declara la procedencia', async () => {
        mocks.locale = 'es';
        mocks.authError = false;
        mocks.summary = {
            holdings: [holding(), holding({ symbol: 'OTRA', quantity: 100, value: 25000 })],
            positionsAsOf: '2026-12-11',
        };
        const { container } = render(await PortfolioOptionsPanel({}));
        expect(screen.getByRole('heading', { name: 'Tu posición en ACME' })).toBeTruthy();
        expect(screen.getByText(/Procedencia: cantidad, precio medio/)).toBeTruthy();
        // Caída del 30 % con put: +1.100 frente al precio medio (250 a 80, precio 100).
        expect(container.textContent).toContain('1.100');
        // 50 acciones quedan fuera de los 2 contratos, a la vista.
        expect(screen.getByText(/50 quedan fuera de la cobertura/)).toBeTruthy();
        expect(screen.queryByText(/Ejemplo grabado, no tu cartera/)).toBeNull();
    });

    it('sin posición fiable cae al ejemplo grabado declarado, sin inventar cifras tuyas', async () => {
        mocks.locale = 'es';
        mocks.authError = false;
        mocks.summary = { holdings: [holding({ currentPrice: null, valuationHold: { reason: 'x', effectiveDate: null } })], positionsAsOf: null };
        render(await PortfolioOptionsPanel({}));
        expect(screen.getByText(/Ejemplo grabado, no tu cartera/)).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Posición de ejemplo en DEMO' })).toBeTruthy();
    });

    it('sin sesión también es ejemplo declarado, en inglés', async () => {
        mocks.locale = 'en';
        mocks.authError = true;
        render(await PortfolioOptionsPanel({}));
        expect(screen.getByText(/Recorded example, not your portfolio/)).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Example position in DEMO' })).toBeTruthy();
    });
});
