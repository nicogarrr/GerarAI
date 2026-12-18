import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CompanyPositionPanel } from '@/components/research/CompanyPositionPanel';
import type { PortfolioHolding } from '@/lib/actions/portfolio.actions';

const holding = (over: Partial<PortfolioHolding> = {}): PortfolioHolding => ({
    symbol: 'TEST', quantity: 10, avgPrice: 100, costReviewMessage: null, currentPrice: 150,
    valuationHold: null, value: 1350, cost: 900, gain: 450, gainPercent: 50, nativeCurrency: 'USD',
    baseCurrency: 'EUR', fxMissing: false, nativeGain: 500, nativeCost: 1000, valueMissing: false,
    firstBuyDate: '2025-01-01', holdingDays: 300, fiscalBucket: 'corto_plazo', ...over,
});
const held = (over: Partial<PortfolioHolding> = {}, weightPercent: number | null = 39.7) =>
    ({ status: 'held' as const, holding: holding(over), weightPercent, positionsAsOf: '2026-10-27' });
const value = (label: string) => screen.getByText(label).parentElement!;

// Panel consulta el ancho del viewport; jsdom no trae matchMedia.
beforeEach(() => { vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });
afterEach(() => vi.unstubAllGlobals());

describe('Company position panel with the same figures as the portfolio', () => {
    it('shows quantity, cost, base value, gain with native detail, weight and date', () => {
        render(<CompanyPositionPanel context={held()} />);
        expect(screen.getByRole('heading', { name: 'Tu posición' })).toBeVisible();
        expect(screen.getByText(/Datos de tu cartera a 27 oct 2026/)).toBeVisible();
        expect(value('Acciones')).toHaveTextContent('10');
        // Precio medio frente a actual en lenguaje llano, sin celda duplicada.
        expect(screen.getByText('Compraste a 100,00 US$ por acción; hoy vale 150,00 US$.')).toBeVisible();
        expect(screen.queryByText('Coste medio')).not.toBeInTheDocument();
        expect(value('Valor actual')).toHaveTextContent('1.350,00 €');
        expect(value('Plusvalía latente')).toHaveTextContent('450,00 € (+50,0 %)');
        expect(value('Plusvalía latente')).toHaveTextContent('500,00 US$ en USD');
        expect(value('Peso')).toHaveTextContent('39,7 %de las posiciones con valor');
        expect(screen.getByRole('link', { name: 'Ver en la cartera' })).toHaveAttribute('href', '/portfolio');
        // Comprar más o vender abre el alta con el símbolo ya elegido.
        expect(screen.getByRole('link', { name: 'Registrar compra o venta' })).toHaveAttribute('href', '/portfolio?anadir=1&simbolo=TEST');
    });
    it('never fills a cost under review, a suspended valuation or a missing FX with zeros', () => {
        const { unmount } = render(<CompanyPositionPanel context={held({ costReviewMessage: 'Divisa del coste de IBKR sin verificar.' })} />);
        expect(value('Coste medio')).toHaveTextContent('En revisión');
        expect(value('Plusvalía latente')).toHaveTextContent('N/D');
        expect(screen.getByRole('status')).toHaveTextContent('Divisa del coste de IBKR sin verificar.');
        unmount();
        const second = render(<CompanyPositionPanel context={held({ valuationHold: { reason: 'Split sin precio verificado', effectiveDate: null } }, null)} />);
        expect(value('Valor actual')).toHaveTextContent('N/D');
        expect(value('Peso')).toHaveTextContent('N/D');
        expect(screen.getByRole('status')).toHaveTextContent('Valoración en suspensión: Split sin precio verificado');
        second.unmount();
        render(<CompanyPositionPanel context={held({ fxMissing: true, valueMissing: true }, null)} />);
        expect(screen.getByRole('status')).toHaveTextContent('Sin valor en EUR: falta el precio o el tipo de cambio.');
        expect(screen.queryByText(/0,00 €/)).not.toBeInTheDocument();
    });
    it('shows the labelled ledger estimate instead of a bare under-review cost', () => {
        render(<CompanyPositionPanel context={held({
            avgPrice: null, costReviewMessage: 'Coste pendiente de revisión.',
            avgPriceUnverified: 87.5, costUnverifiedBasis: 'trades_ledger',
        })} />);
        expect(value('Coste medio')).toHaveTextContent('87,50 US$');
        expect(value('Coste medio')).toHaveTextContent('desde tus operaciones, sin conciliar');
        expect(value('Coste medio')).not.toHaveTextContent('En revisión');
    });
    it('distinguishes unknown acquisition cost from missing price or FX', () => {
        render(<CompanyPositionPanel context={held({ avgPrice: 0, cost: 0, nativeCost: null,
            costReviewMessage: null, fxMissing: true, valueMissing: false })} />);
        expect(value('Coste medio')).toHaveTextContent('N/D');
        expect(value('Valor actual')).toHaveTextContent('1.350,00 €');
        expect(value('Plusvalía latente')).toHaveTextContent('N/D');
        expect(screen.getByRole('status')).toHaveTextContent('Coste de adquisición desconocido');
        expect(screen.queryByText(/falta el precio o el tipo de cambio/)).not.toBeInTheDocument();
        expect(screen.queryByText('0,00 US$')).not.toBeInTheDocument();
    });
    it('keeps a known native average cost when only the historical FX of the base cost is missing', () => {
        // Ledger con una compra sin cambio BCE de su fecha: cost_basis_base null
        // (cost 0 en la acción) pero precio medio nativo y valor actual conocidos.
        render(<CompanyPositionPanel context={held({ avgPrice: 100, cost: 0, gain: 0, nativeCost: 1000,
            nativeGain: 500, costReviewMessage: null, fxMissing: true, valueMissing: false })} />);
        expect(screen.getByText('Compraste a 100,00 US$ por acción; hoy vale 150,00 US$.')).toBeVisible();
        expect(value('Valor actual')).toHaveTextContent('1.350,00 €');
        expect(value('Plusvalía latente')).toHaveTextContent('N/D');
        expect(value('Plusvalía latente')).toHaveTextContent('500,00 US$ en USD');
        expect(screen.getByRole('status')).toHaveTextContent('Sin coste en EUR: falta el tipo de cambio de alguna compra.');
        expect(screen.queryByText(/Coste de adquisición desconocido/)).not.toBeInTheDocument();
    });
    it('renders nothing without a position and an explicit message when loading failed', () => {
        const { container, unmount } = render(<CompanyPositionPanel context={{ status: 'not_held' }} />);
        expect(container).toBeEmptyDOMElement();
        unmount();
        render(<CompanyPositionPanel context={{ status: 'error', message: 'No se pudo cargar tu posición en esta empresa.' }} />);
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo cargar tu posición en esta empresa.');
        expect(screen.getByRole('link', { name: 'Ir a la cartera' })).toHaveAttribute('href', '/portfolio');
    });
    it('la cifra principal manda: valor y peso se leen antes que el detalle', () => {
        const { container } = render(<CompanyPositionPanel context={held()} />);
        const text = (container.textContent ?? '').replace(/[\u00a0\u202f]/g, ' ');
        const order = ['Valor actual', '1.350,00 €', 'Peso', '39,7 %', 'Plusvalía latente', 'Compraste a', 'Acciones', 'Primera compra'];
        const positions = order.map((part) => text.indexOf(part));
        expect(positions.every((pos) => pos >= 0)).toBe(true);
        expect([...positions].sort((a, b) => a - b)).toEqual(positions);
        // La cifra principal es tipográficamente la mayor del panel.
        expect(value('Valor actual').querySelector('dd')).toHaveClass('text-3xl');
    });
    it('sin cotización de hoy no dice «hoy vale»: el coste medio queda rotulado en el detalle', () => {
        const a = render(<CompanyPositionPanel context={held({ quoteMissing: true, gain: 0, gainPercent: 0, nativeGain: null })} />);
        expect(screen.queryByText(/hoy vale/)).not.toBeInTheDocument();
        expect(value('Coste medio')).toHaveTextContent('100,00 US$');
        a.unmount();
        const b = render(<CompanyPositionPanel context={held({ valuationHold: { reason: 'Split', effectiveDate: null }, currentPrice: null })} />);
        expect(screen.queryByText(/hoy vale/)).not.toBeInTheDocument();
        expect(value('Coste medio')).toHaveTextContent('100,00 US$');
        b.unmount();
        render(<CompanyPositionPanel context={held({ costReviewMessage: 'Coste en revisión.' })} />);
        expect(screen.queryByText(/Compraste a/)).not.toBeInTheDocument();
        expect(value('Coste medio')).toHaveTextContent('En revisión');
    });
    it('in English the plain-language line reads in English', () => {
        render(<CompanyPositionPanel locale="en" context={held()} />);
        expect(screen.getByText('You bought at $100.00 per share; today it is worth $150.00.')).toBeVisible();
        expect(value('Current value')).toHaveTextContent('€1,350.00');
    });
    it('in English the load failure reads in English', () => {
        render(<CompanyPositionPanel locale="en" context={{ status: 'error', message: 'No se pudo cargar tu posición en esta empresa.' }} />);
        expect(screen.getByRole('status')).toHaveTextContent('Your position in this company could not be loaded.');
        expect(screen.getByRole('status')).not.toHaveTextContent('No se pudo');
    });
});
