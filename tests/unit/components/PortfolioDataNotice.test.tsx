import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import PortfolioDataNotice, { cashBusinessLag, cashFreshness } from '@/components/portfolio/PortfolioDataNotice';
import type { PortfolioDataQuality } from '@/lib/actions/portfolio.actions';
const quality: PortfolioDataQuality = {
 status: 'incomplete', positions: 7, missing_cost_positions: 0,
 position_dates: ['2026-10-29'], cash_dates: ['2026-10-28'],
 position_sources: ['ibkr_flex'], cash_sources: ['ibkr_flex'], cash_native: {EUR: 0.57, USD: -9954.44},
 snapshots: 20, complete_snapshots: 1, return_observations: 0,
 latest_snapshot_date: '2026-10-29', latest_pricing_coverage: 1,
 cost_review_positions: 1, cost_unverified_positions: 0,
 twr_chain: { status: 'broken', unlinked_snapshots: 2, first_unlinked_date: '2026-10-15' },
 reasons: ['mixed_valuation_dates', 'ibkr_cost_mismatch'],
};
describe('PortfolioDataNotice', () => {
 it('keeps dates in closed audit details without a mixed-date warning', () => {
  render(<PortfolioDataNotice quality={quality} />);
  const dates=screen.getByText(/Datos de cartera: posiciones a/);
  const details=dates.closest('details');
  expect(details).not.toBeNull();
  expect(details).not.toHaveAttribute('open');
  // El resumen del desplegable anuncia que dentro están las fechas.
  expect(details?.querySelector('summary')).toHaveTextContent('Fechas, caja por divisa e historial');
  expect(dates).toHaveTextContent('29 oct 2026');
  expect(dates).toHaveTextContent('28 oct 2026');
  expect(screen.queryByText(/Posiciones y caja tienen fechas distintas/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Yahoo|FX|foto conciliada del mismo día/)).not.toBeInTheDocument();
  expect(screen.getByText(/La cobertura de precios no acredita/)).toBeInTheDocument();
 });
 it('preserves actionable missing-cost warning behind the (i), one discreet line up front', () => {
  render(<PortfolioDataNotice quality={{...quality,missing_cost_positions:1}} mode="warnings" />);
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/Datos a 29 oct 2026 · caja a 28 oct 2026/);
  expect(screen.queryByText(/Falta una base de coste válida/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  expect(screen.getByText(/Falta una base de coste válida/)).toHaveTextContent('1 posición');
 });
});

describe('PortfolioDataNotice: aviso de caja desfasada (A11)', () => {
 const staleQuality: PortfolioDataQuality = {
  ...quality,
  // Caso de vivo 11-dic: posiciones a 11 dic 2026, caja a 27 nov 2026.
  position_dates: ['2026-12-11'], cash_dates: ['2026-11-27'],
 };
 it('con la caja 14 días por detrás: una línea discreta y el desfase tras la (i)', () => {
  render(<PortfolioDataNotice quality={staleQuality} mode="warnings" />);
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/Datos a 11 dic 2026 · caja a 27 nov 2026/);
  expect(screen.queryByText(/La caja va 14 días por detrás/)).not.toBeInTheDocument();
  expect(document.body.innerHTML).not.toContain('amber');
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  const warning = screen.getByText(/La caja va 14 días por detrás/);
  expect(warning).toHaveTextContent('11 dic 2026');
  expect(warning).toHaveTextContent('27 nov 2026');
  expect(screen.getAllByText(/La caja va 14 días por detrás/)).toHaveLength(1);
 });
 it('en modo detalle (Historial) no repite avisos ni valoraciones guardadas', () => {
  // Los avisos ya van tras la (i) de Resumen y el tearsheet de Historial
  // ya declara valoraciones/observaciones: repetir el bloque en cada
  // pestaña era el duplicado de la auditoría. Quedan fechas y caja.
  render(<PortfolioDataNotice quality={staleQuality} mode="details" />);
  expect(screen.getByText(/Datos de cartera: posiciones a/)).toBeInTheDocument();
  expect(screen.queryByText(/La caja va 14 días por detrás/)).not.toBeInTheDocument();
  expect(screen.queryByText(/valoraciones guardadas/)).not.toBeInTheDocument();
 });
 it('no deja que una fecha de caja reciente oculte otra antigua, y usa la última fecha de posiciones', () => {
  render(<PortfolioDataNotice quality={{ ...staleQuality, position_dates: ['2026-12-03', '2026-12-11'], cash_dates: ['2026-12-11', '2026-11-27'] }} mode="warnings" />);
  // La línea declara el corte por la posición más antigua (la misma
  // fecha del titular, data_as_of mínimo), no por la más reciente.
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/Datos a 3 dic 2026 · caja a 27 nov 2026/);
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  const warning = screen.getByText(/Parte de la caja va hasta 14 días/);
  expect(warning).toHaveTextContent('última fecha de posiciones');
  expect(warning).toHaveTextContent('27 nov 2026');
 });
 it('caja del viernes con posiciones del jueves siguiente ya avisa: 4 días hábiles, como el backend', () => {
  // 11 dic 2026 (vie) -> 17 dic (jue): 6 días naturales pero 4 hábiles;
  // la foto diaria ya excluye esa caja y el MWRR no se calcula.
  expect(cashBusinessLag('2026-12-11', '2026-12-17')).toBe(4);
  expect(cashBusinessLag('2026-12-11', '2026-12-16')).toBe(3);
  const fresh = cashFreshness({ ...staleQuality, position_dates: ['2026-12-15', '2026-12-17'], cash_dates: ['2026-12-11'] });
  expect(fresh.positionsDate).toBe('2026-12-15');
  expect(fresh.positionsNewest).toBe('2026-12-17');
  expect(fresh.stale?.days).toBe(6);
  render(<PortfolioDataNotice quality={{ ...staleQuality, position_dates: ['2026-12-17'], cash_dates: ['2026-12-11'] }} mode="warnings" />);
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  expect(screen.getByText(/La caja va 6 días por detrás/)).toBeInTheDocument();
 });
 it.each([[], ['2026-02-30'], ['2026-12-11', 'fecha inválida']])('no da por verificadas fechas no disponibles', (...dates) => {
  render(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: dates }} mode="warnings" />);
  expect(screen.queryByText(/No se puede comprobar si toda la caja/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  expect(screen.getByText(/No se puede comprobar si toda la caja/)).toBeInTheDocument();
 });
 it('no confunde cartera sin caja con caja de fecha desconocida y avisa pasado el arrastre hábil', () => {
  const { rerender } = render(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: [], cash_native: {} }} mode="warnings" />);
  // Sin caja: solo la fecha de posiciones; la (i) es por el coste en
  // revisión del fixture, no por frescura de caja desconocida.
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/Datos a 11 dic 2026/);
  expect(screen.getByTestId('portfolio-freshness-line')).not.toHaveTextContent(/caja a/);
  rerender(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: ['2026-12-04'] }} mode="warnings" />);
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  expect(screen.getByText(/La caja va 7 días/)).toBeInTheDocument();
 });
 it('posiciones de dos días con caja al día: línea declara fechas mezcladas y la (i) el rango', () => {
  render(<PortfolioDataNotice quality={{ ...staleQuality, position_dates: ['2026-12-15', '2026-12-17'], cash_dates: ['2026-12-15'] }} mode="warnings" />);
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/fechas mezcladas/);
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  const warning = screen.getByText(/el patrimonio neto mezcla fechas/);
  expect(warning).toHaveTextContent('15 dic 2026');
  expect(warning).toHaveTextContent('17 dic 2026');
 });
 it('con un día de desfase no hay aviso (es el desfase habitual del bróker)', () => {
  render(<PortfolioDataNotice quality={quality} />);
  expect(screen.queryByText(/días por detrás/)).not.toBeInTheDocument();
 });
});

describe('PortfolioDataNotice: linaje de precios', () => {
 const lineageQuality: PortfolioDataQuality = {
  ...quality,
  position_dates: ['2026-12-11'], cash_dates: ['2026-12-11'],
  cost_review_positions: 0,
  lineage: {
   price_levels: { market: 5, trade_average: 0, carried_forward: 1, missing: 1 },
   affected_total: 2,
   affected: [
    {
     ticker: 'OLD', level: 'carried_forward', action: 'refresh_quote',
     provider: 'Yahoo Finance', dataset: 'quotes', source: 'yahoo_finance',
     license_class: 'personal_use_only', observed_at: '2026-12-02',
     published_at: null, fetched_at: '2026-12-02',
     freshness: { status: 'stale', age_days: 9, stale_after_days: 4 },
     attribution: 'Yahoo Finance', commercial_use_allowed: false,
     redistribution_allowed: false, export_allowed: false,
    },
    {
     ticker: 'NON', level: 'missing', action: 'refresh_quote',
     provider: 'Registro manual', dataset: 'quotes', source: 'manual',
     license_class: 'user_own', observed_at: '2026-12-11',
     published_at: null, fetched_at: null,
     freshness: { status: 'fresh', age_days: 0, stale_after_days: 4 },
     attribution: null, commercial_use_allowed: true,
     redistribution_allowed: true, export_allowed: true,
    },
   ],
   sources: [],
   export_blocked_fields: [
    { field: 'market_price', provider: 'Yahoo Finance', license_class: 'personal_use_only', reason: 'personal_use_only' },
   ],
  },
 };
 it('una línea compacta con el conteo y el detalle tras la (i)', () => {
  render(<PortfolioDataNotice quality={lineageQuality} mode="warnings" />);
  expect(screen.getByTestId('portfolio-freshness-line')).toHaveTextContent(/2 precios por revisar/);
  expect(screen.queryByText(/precio arrastrado/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
  expect(screen.getByText(/OLD: precio arrastrado de una sesión anterior · Yahoo Finance · 2 dic 2026/)).toBeInTheDocument();
  expect(screen.getByText(/NON: sin precio vigente/)).toBeInTheDocument();
  expect(screen.getByText(/uso personal o sin derechos de redistribución acreditados/)).toBeInTheDocument();
 });
 it('sin afectadas no añade texto a la línea', () => {
  render(<PortfolioDataNotice quality={{ ...lineageQuality, lineage: { ...lineageQuality.lineage!, affected_total: 0, affected: [], export_blocked_fields: [] } }} mode="warnings" />);
  expect(screen.getByTestId('portfolio-freshness-line')).not.toHaveTextContent(/por revisar/);
 });
});
