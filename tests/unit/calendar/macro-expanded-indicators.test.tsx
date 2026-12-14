import { render, screen, within } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it } from 'vitest';
import { FedLiquiditySection } from '@/components/calendar/FedLiquidityIndicators';
import { SofrIorbSection } from '@/components/calendar/SofrIorbIndicators';
import { CpiEffectsSection } from '@/components/calendar/CpiEffectsIndicators';
import { TreasuryAuctionsSection } from '@/components/calendar/TreasuryAuctionsIndicators';
import { createTranslator } from '@/lib/i18n/translate';
import { createFormatters } from '@/lib/format';
import type { SofrIorbResult, CpiEffectsResult, TreasuryAuctionsResult, FedLiquidityResult } from '@/lib/actions/macro-calendar.actions';

const ti = createTranslator('en');
const format = createFormatters('en');
const date = (value: string) => format.formatMarketDate(value);
const month = (value: string) => format.formatMarketDate(`${value}-01`, { month: 'long', year: 'numeric' });
const n = (value: number) => format.formatNumber(value);
const sofr: SofrIorbResult = {
    status: 'desfasado', periodo: '2026-11-27', sofr_pct: '4', iorb_pct: '4', diferencial_pb: '0', aviso: null,
    fuente_sofr: 'New York Fed', fuente_sofr_url: 'https://www.newyorkfed.org/markets/reference-rates/sofr',
    fuente_iorb: 'Board', fuente_iorb_url: 'https://www.federalreserve.gov/releases/h15/', nota: '', atribucion: 'NY Fed license', aviso_dtcc: 'DTCC license',
};
const fed: FedLiquidityResult = {
    status: 'desfasado', atribucion: 'Source attribution', indicators: [{ id: 'fed_liquidez_neta', nombre: '', unidad: 'millones de USD', fuente: '', fuente_url: 'https://www.federalreserve.gov/releases/h41/', territorio: null, actualizado: '2026-11-26', valor: 0, periodo: '2026-11-25', periodo_texto: 'Miércoles', estado: 'desfasado', aviso: null }],
};
const cpi: CpiEffectsResult = { status: 'partial', fuente: '', fuente_url: 'https://www.bls.gov/', atribucion: 'BLS attribution', nota: '', periodo: '2026-08', stale: true, aviso: null, tables: [
    { tabla: 6, horizonte_meses: 1, ajuste_estacional: true, fuente_url: 'https://www.bls.gov/table6', unidad: 'pp', status: 'partial', aviso: null, efectos_pp: { food: '0', shelter: ' ' } },
    { tabla: 7, horizonte_meses: 12, ajuste_estacional: false, fuente_url: 'http://example.test/table7', unidad: 'pp', status: 'unavailable', aviso: null, efectos_pp: { food: '100' } },
] };
const auction: TreasuryAuctionsResult = { status: 'ok', fuente: '', fuente_url: 'https://treasurydirect.gov/auctions/results', ventana_dias: 7, zona_fecha: 'America/New_York', aviso: null, auctions: [
    { cusip: 'TEST', tipo: 'TIPS', plazo: '5-Year', fecha_subasta: '2026-12-04', tipo_tasa: 'high_real_yield', tasa_porcentaje: '2.3', bid_to_cover: '  ', importe_ofertado_usd: '123456' },
] };

describe('new macro sections', () => {
    it('keeps the observed Wednesday and release date distinct, including a real zero', () => {
        render(<FedLiquiditySection data={fed} ti={ti} formatValue={n} formatDate={date} />);
        openInfoTips();
        expect(screen.getByText('0')).toBeVisible();
        expect(screen.getByText(/Data for Nov 25, 2026/)).toBeVisible();
        expect(screen.getByText(/Released on Nov 26, 2026/)).toBeVisible();
        expect(screen.getByText(/not an official Federal Reserve figure/)).toBeVisible();
    });
    it('keeps a zero-bp pair and notices, but never a pair with a blank leg', () => {
        const make = (data: SofrIorbResult) => <SofrIorbSection data={data} ti={ti} formatPct={n} formatSpread={n} formatDate={date} />;
        const v = render(make(sofr));
        openInfoTips();
        expect(screen.getByText('0 bp')).toBeVisible();
        expect(screen.getByText(/latest verifiable pair is outdated/)).toBeVisible();
        expect(screen.getByText('DTCC license')).toHaveAttribute('lang', 'en');
        v.rerender(make({ ...sofr, iorb_pct: '' }));
        expect(screen.queryByText('0 bp')).not.toBeInTheDocument();
        expect(screen.getByText(/No verifiable SOFR and IORB pair/)).toBeVisible();
    });
    it('shows both stale and partial warnings without filling blank effects or showing an unverified table', () => {
        render(<CpiEffectsSection data={cpi} ti={ti} formatValue={n} formatMonth={month} />);
        openInfoTips();
        expect(screen.getByText(/Data for August 2026/)).toBeVisible();
        expect(screen.getAllByText('0 pp')).toHaveLength(1);
        expect(screen.queryByText('100 pp')).not.toBeInTheDocument();
        expect(screen.getByText(/rows cannot be added/)).toBeVisible();
        expect(screen.getByText(/Partial coverage/)).toBeVisible();
        expect(screen.getByText(/latest verified month is outdated/)).toBeVisible();
        expect(screen.getAllByRole('link')).toHaveLength(1);
    });
    it('labels real yield and distinguishes completed-auction absence from source failure', () => {
        const make = (data: TreasuryAuctionsResult) => <TreasuryAuctionsSection data={data} ti={ti} formatRate={n} formatMoneyUsd={(v) => format.formatMoney(v, 'USD', { maximumFractionDigits: 0 })} formatDate={date} />;
        const v = render(make(auction));
        expect(screen.getByText(/High real yield: 2.3/)).toBeVisible();
        expect(screen.getByText(/Offering amount: \$123,456/)).toBeVisible();
        expect(screen.queryByText(/Bid-to-cover:/)).not.toBeInTheDocument();
        v.rerender(make({ ...auction, status: 'unavailable' }));
        expect(within(screen.getByRole('status')).getByText(/not returning verifiable/)).toBeVisible();
        expect(screen.queryByText(/High real yield/)).not.toBeInTheDocument();
        v.rerender(make({ ...auction, status: 'sin_datos', auctions: [] }));
        expect(screen.getByRole('status')).toHaveTextContent(/No completed auctions/);
    });
});
