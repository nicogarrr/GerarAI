/**
 * Tarjetas de cartera en blanco (re-test 18-dic-2026): los esqueletos de
 * pestaña eran una caja de 200 px casi vacía, sin texto visible, sin plazo y
 * sordos al error del chunk diferido; las tarjetas del resumen enseñaban un
 * «—» pelado mientras llegaba el tearsheet. La carga se declara con texto
 * legible y resuelve a estado degradado con reintento.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';


// i18n con los textos reales en español de las claves que pinta este frente;
// el resto devuelve la clave (no se aserta).
const STRINGS: Record<string, string> = {
    'portfolio.tabs.loadingSection': 'Cargando la sección',
    'portfolio.tabs.loadingChart': 'Cargando gráfico',
    'ui.system.timedOutTitle': 'Esta sección tarda demasiado en cargar',
    'ui.system.timedOutBody': 'Sin respuesta en {seconds} s. Reinténtalo.',
    'ui.system.failedAt': 'Fallo detectado a las {time}',
    'common.actions.retry': 'Reintentar',
    'common.states.loading': 'Cargando...',
};
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string, params?: Record<string, unknown>) => {
        let text = STRINGS[key] ?? key;
        for (const [name, value] of Object.entries(params ?? {})) text = text.replace(`{${name}}`, String(value));
        return text;
    },
    useFormat: () => ({
        formatMoney: (v: number, c: string) => `${v} ${c}`,
        formatPercent: (v: number | null) => `${v}%`,
        formatDate: (d: string) => d,
        formatNumber: (v: number) => String(v),
        formatUserDateTime: () => '00:00:00',
    }),
}));

vi.mock('next/navigation', () => ({
    useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio', useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock('next/dynamic', () => ({
    default: () => function LazyStub() { return null; },
}));
vi.mock('@/components/portfolio/PortfolioDataNotice', () => ({
    default: () => null,
    cashFreshness: () => ({ cashDate: null }),
    cashBusinessLag: () => null,
    CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS: 5,
}));
vi.mock('@/components/portfolio/PortfolioSummary', () => ({ default: () => <div>summary</div> }));
vi.mock('@/components/portfolio/PortfolioAllocation', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioTearsheet', () => ({ default: () => null }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/RefreshPortfolioButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/SavingsProjection', () => ({ default: () => null }));

import { NavChartLoading, TabFallback, TabSkeleton } from '@/components/portfolio/PortfolioTabs';
import PortfolioAtAGlance from '@/components/portfolio/PortfolioAtAGlance';
import type { PortfolioSummary } from '@/lib/actions/portfolio.actions';

afterEach(() => { vi.useRealTimers(); });

describe('esqueletos de cartera legibles y con plazo', () => {
    it('la sección en carga dice qué pasa con texto visible, no una caja vacía', () => {
        render(<TabSkeleton />);
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent('Cargando la sección');
        expect(status).toHaveAttribute('aria-busy', 'true');
        expect(status.className).not.toContain('min-h-[200px]');
    });

    it('el gráfico en carga también declara su estado con texto visible', () => {
        render(<NavChartLoading />);
        expect(screen.getByRole('status')).toHaveTextContent('Cargando gráfico');
    });

    it('si el chunk diferido falla, hay error con reintento en vez de esqueleto eterno', () => {
        const retry = vi.fn();
        render(<TabFallback error={new Error('chunk')} retry={retry} />);
        expect(screen.getByRole('alert')).toHaveTextContent('Esta sección tarda demasiado en cargar');
        fireEvent.click(screen.getByRole('button', { name: /Reintentar/ }));
        expect(retry).toHaveBeenCalledTimes(1);
    });

    it('pasado el plazo sin chunk, el esqueleto resuelve a estado degradado', () => {
        vi.useFakeTimers();
        render(<TabFallback />);
        expect(screen.getByRole('status')).toHaveTextContent('Cargando la sección');
        act(() => { vi.advanceTimersByTime(15_000); });
        expect(screen.queryByText('Cargando la sección')).not.toBeInTheDocument();
        expect(screen.getByRole('alert')).toHaveTextContent('Esta sección tarda demasiado en cargar');
        expect(screen.getByRole('button', { name: /Reintentar/ })).toBeInTheDocument();
    });

    it('las tarjetas del resumen declaran la carga en vez de un «—» mudo', () => {
        const summary = {
            totalValue: 16000, totalCost: 8000, totalGain: 2000, totalGainPercent: 25,
            equityValue: 15800, cash: 200, baseCurrency: 'EUR', status: 'ok',
            missingFx: [], valuationHold: [],
            holdings: [{ symbol: 'A', quantity: 10, avgPrice: 800, cost: 8000, value: 10000, gain: 2000, gainPercent: 25, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null }],
        } as unknown as PortfolioSummary;
        // Tearsheet que nunca llega: rentabilidad y riesgo quedan en carga.
        const pending = new Promise<{ value: null; error: string | null }>(() => {});
        render(<PortfolioAtAGlance summary={summary} tearsheet={pending} hideNetWorth />);
        const loading = screen.getAllByRole('status');
        expect(loading).toHaveLength(2);
        for (const card of loading) {
            expect(card).toHaveTextContent('Cargando...');
            expect(card).toHaveAttribute('aria-busy', 'true');
        }
    });
});
