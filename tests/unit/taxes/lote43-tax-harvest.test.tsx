import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { describe, expect, it, vi, afterEach } from 'vitest';

import TaxHarvestView from '@/components/taxes/TaxHarvestView';
import type { TaxRecord } from '@/lib/actions/taxes.actions';
import { LocaleProvider } from '@/lib/i18n/client';

afterEach(cleanup);

const baseHarvest = (extra: Record<string, unknown> = {}): TaxRecord => ({
    available: true,
    as_of: '2026-12-10',
    disclaimer: 'Simulación.',
    realized: { net_gyp_base: 0 },
    candidates: [],
    ...extra,
} as unknown as TaxRecord);

describe('TaxHarvestView (lote 43)', () => {
    it('sin informe: role=status con el aviso', () => {
        render(<TaxHarvestView harvest={null} year={2026} force={false} />);
        expect(screen.getByRole('status').textContent).toContain('Sin informe fiscal disponible');
    });

    it('fuera de temporada: con next_season lo anuncia y con onForce ofrece boton que lo invoca', () => {
        const onForce = vi.fn();
        render(<TaxHarvestView harvest={baseHarvest({ available: false, next_season: '2026-12-31' })} year={2026} force={false} onForce={onForce} />);
        expect(screen.getByText('Fuera de temporada')).toBeTruthy();
        expect(screen.getByText(/Próxima temporada/)).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Calcular bajo demanda' }));
        expect(onForce).toHaveBeenCalledTimes(1);
    });

    it.each([['es', '31 dic 2026'], ['en', 'Dec 31, 2026']] as const)('CF-10: ventana fiscal en %s usa fechas de calendario localizadas', (locale, label) => {
        const { rerender } = render(<LocaleProvider locale={locale}><TaxHarvestView harvest={baseHarvest({ available: false, next_season: '2026-12-31' })} year={2026} force={false} /></LocaleProvider>);
        expect(screen.getByRole('status')).toHaveTextContent(label);
        rerender(<LocaleProvider locale={locale}><TaxHarvestView harvest={baseHarvest({ year_end: { days_left: 2, sell_by: '2026-12-31' } })} year={2026} force={false} /></LocaleProvider>);
        expect(screen.getByText(locale === 'es' ? /Quedan 2 días/ : /2 days left/)).toHaveTextContent(label);
    });

    it('fuera de temporada sin onForce: enlaza a /taxes/cosecha?force=1', () => {
        render(<TaxHarvestView harvest={baseHarvest({ available: false })} year={2026} force={false} />);
        expect(screen.getByRole('link', { name: 'Calcular bajo demanda' })).toHaveAttribute('href', '/taxes/cosecha?force=1');
    });

    it('candidatos y sin-datos malformados se filtran; los buenos se pintan', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            candidates: [null, 'basura', { no_ticker: true }, { ticker: 'ACS', quantity: 10, currency: 'EUR', price_native: 40, price_date: '2026-12-09', price_source: 'cotizacion', price_stale: false, proceeds_eur: 400, cost_eur: 500, latent_loss_eur: -100, blocked_loss_eur: 0, computable_loss_eur: -100 }],
            sin_perdida_latente: [null, { ticker: 'SAN' }],
            sin_datos: ['x', { ticker: 'IBE', reason: 'Sin cotización' }, { ticker: 'FER' }, { ticker: 'GRF', reason: 42 }],
            method: 'FIFO según art. 94 LIRPF',
        })} year={2026} force={false} />);
        expect(screen.getAllByText(/ACS/).length).toBeGreaterThan(0);
        expect(screen.getByText('IBE')).toBeTruthy();
        expect(screen.getByText(/Sin cotización/)).toBeTruthy();
        expect(screen.getByText(/SAN/)).toBeTruthy();
        // Pin de ausencia (mata el mutante que quita el filtro reason: string):
        // las entradas de sin_datos sin reason valido NO aparecen.
        expect(screen.queryByText('FER')).toBeNull();
        expect(screen.queryByText('GRF')).toBeNull();
        expect(screen.getByText('FIFO según art. 94 LIRPF')).toBeTruthy();
    });

    it('el disclaimer no es bloque amarillo: tras la (i) del titulo, integro', () => {
        render(<TaxHarvestView harvest={baseHarvest()} year={2026} force={false} />);
        expect(screen.queryByText('Simulación.')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Borrador, no asesoramiento fiscal' }));
        expect(screen.getByText('Simulación.')).toBeTruthy();
    });

    it('fuentes del metodo: etiqueta conocida para claves LIRPF y la clave en crudo para desconocidas', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            method: 'FIFO',
            sources: { lirpf_art_33_5_f: 'https://example.com/33', otra_fuente: 'https://example.com/x' },
        })} year={2026} force={false} />);
        expect(screen.getByRole('link', { name: 'Art. 33.5.f LIRPF' })).toHaveAttribute('href', 'https://example.com/33');
        expect(screen.getByRole('link', { name: 'otra_fuente' })).toHaveAttribute('href', 'https://example.com/x');
    });
});

describe('TaxHarvestView: optimizador fiscal (P9)', () => {
    it('pinta la combinación que cubre, el exceso y lo que no hace falta vender', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            optimizer: {
                available: true,
                selected: [{ ticker: 'ACS', computable_loss_eur: 8000 }, { ticker: 'IBE', computable_loss_eur: 5000 }],
                excess_carryforward_eur: 3000,
                uncovered_gains_eur: 0,
                not_needed_this_year: [{ ticker: 'FER', computable_loss_eur: 1000 }],
            },
        })} year={2026} force={false} />);
        expect(screen.getByTestId('harvest-optimizer')).toBeTruthy();
        expect(screen.getByText(/ACS.*IBE/)).toBeTruthy();
        expect(screen.getByText(/No hace falta vender este año: FER/)).toBeTruthy();
        expect(screen.getByText(/queda como pérdida pendiente/)).toBeTruthy();
    });

    it('sin optimizador disponible no pinta la sección (el motivo ya va arriba)', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            optimizer: { available: false, reason: 'sin ganancia compensable conocida', selected: [] },
        })} year={2026} force={false} />);
        expect(screen.queryByTestId('harvest-optimizer')).toBeNull();
    });
});
