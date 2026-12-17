import { render, screen, fireEvent, cleanup, within } from '@testing-library/react';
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

    it('el aviso localizado no depende del texto libre de la respuesta y queda tras la (i) del título', () => {
        render(<TaxHarvestView harvest={baseHarvest()} year={2026} force={false} />);
        expect(screen.queryByText('Simulación.')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Borrador, no asesoramiento fiscal' }));
        expect(screen.getByText(/Simulación orientativa, no asesoramiento fiscal/)).toBeTruthy();
        expect(screen.queryByText('Simulación.')).toBeNull();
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
    it('presenta la combinación y el exceso como simulación, sin recomendar operaciones', () => {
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
        expect(screen.getByText(/Fuera de la combinación simulada: FER/)).toBeTruthy();
        expect(screen.getByText(/podría quedar pendiente/)).toBeTruthy();
        expect(screen.queryByText(/No hace falta vender/)).toBeNull();
    });

    it('sin optimizador disponible no pinta la sección (el motivo ya va arriba)', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            optimizer: { available: false, reason: 'sin ganancia compensable conocida', selected: [] },
        })} year={2026} force={false} />);
        expect(screen.queryByTestId('harvest-optimizer')).toBeNull();
    });
});


describe('TaxHarvestView: cobertura de la regla de recompra', () => {
    it.each([
        ['es', 'Posiciones no evaluadas', 'No hay candidatos en esta revisión.', /clasificación.*pendiente/i, /no admite.*plazo/i, /motivo.*no está disponible/i],
        ['en', 'Positions not assessed', 'No candidates in this review.', /classification is pending/i, /does not support.*window/i, /reason.*is not available/i],
    ] as const)('separa la exclusión del resultado vacío en %s', (locale, title, empty, pending, unsupported, unknown) => {
        render(<LocaleProvider locale={locale}><TaxHarvestView harvest={baseHarvest({
            repurchase_cases_excluded: [
                { ticker: 'BME-UNK', reason: 'wash_sale_pending_classification', wash_sale_rule: null },
                { ticker: 'TEST-OTC', reason: 'wash_sale_rule_not_supported_by_harvest', wash_sale_rule: 'es-irpf-1y' },
                { ticker: 'FUTURE', reason: 'future_reason' },
                { ticker: 'BME-UNK', reason: 'wash_sale_pending_classification' },
                { ticker: 'BAD', reason: 1 },
            ],
        })} year={2026} force={false} /></LocaleProvider>);
        const notice = within(screen.getByRole('region', { name: title }));
        expect(notice.getAllByRole('listitem')).toHaveLength(3);
        expect(notice.getByText('BME-UNK').parentElement).toHaveTextContent(pending);
        expect(notice.getByText('TEST-OTC').parentElement).toHaveTextContent(unsupported);
        expect(notice.getByText('FUTURE').parentElement).toHaveTextContent(unknown);
        expect(notice.queryByText('BAD')).toBeNull();
        expect(screen.getByRole('status')).toHaveTextContent(empty);
        expect(screen.queryByText(/Ninguna posición abierta|No open position/)).toBeNull();
    });

    it('mantiene el vacío normal cuando no hay exclusiones', () => {
        render(<TaxHarvestView harvest={baseHarvest({ repurchase_cases_excluded: [] })} year={2026} force={false} />);
        expect(screen.getByRole('status')).toHaveTextContent('Ninguna posición abierta tiene minusvalía latente computable.');
        expect(screen.queryByRole('region', { name: 'Posiciones no evaluadas' })).toBeNull();
    });

    it('conserva candidatos y exclusiones en una cartera mixta', () => {
        render(<TaxHarvestView harvest={baseHarvest({
            candidates: [{ ticker: 'ACS', quantity: 1, currency: 'EUR', price_native: 40, price_date: '2026-12-09', price_source: 'cotizacion', price_stale: false, proceeds_eur: 40, cost_eur: 50, latent_loss_eur: -10, blocked_loss_eur: 0, computable_loss_eur: -10 }],
            repurchase_cases_excluded: [{ ticker: 'OTC', reason: 'wash_sale_rule_not_supported_by_harvest' }],
        })} year={2026} force={false} />);
        expect(screen.getByRole('cell', { name: 'ACS' })).toBeInTheDocument();
        expect(within(screen.getByRole('region', { name: 'Posiciones no evaluadas' })).getByText('OTC')).toBeInTheDocument();
        expect(screen.queryByText('No hay candidatos en esta revisión.')).toBeNull();
    });
});
