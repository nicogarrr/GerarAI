import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import PortfolioDataNotice from '@/components/portfolio/PortfolioDataNotice';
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
 it('preserves actionable missing-cost warning without inventing returns', () => {
  render(<PortfolioDataNotice quality={{...quality,missing_cost_positions:1}} />);
  expect(screen.getByText(/Falta una base de coste válida/)).toHaveTextContent('1 posición');
 });
});

describe('PortfolioDataNotice: aviso de caja desfasada (A11)', () => {
 const staleQuality: PortfolioDataQuality = {
  ...quality,
  // Caso de vivo 11-dic: posiciones a 11 dic 2026, caja a 27 nov 2026.
  position_dates: ['2026-12-11'], cash_dates: ['2026-11-27'],
 };
 it('con la caja 14 días por detrás avisa con el desfase y las dos fechas', () => {
  render(<PortfolioDataNotice quality={staleQuality} />);
  const warning = screen.getByText(/La caja va 14 días por detrás/);
  expect(warning).toHaveTextContent('11 dic 2026');
  expect(warning).toHaveTextContent('27 nov 2026');
  // Una sola vez: el aviso vive en warnings, no duplicado en el detalle.
  expect(screen.getAllByText(/La caja va 14 días por detrás/)).toHaveLength(1);
 });
 it('en modo detalle el aviso va junto a las fechas', () => {
  render(<PortfolioDataNotice quality={staleQuality} mode="details" />);
  expect(screen.getByText(/Datos de cartera: posiciones a/)).toBeInTheDocument();
  expect(screen.getByText(/La caja va 14 días por detrás/)).toBeInTheDocument();
 });
 it('no deja que una fecha de caja reciente oculte otra antigua, y usa la última fecha de posiciones', () => {
  render(<PortfolioDataNotice quality={{ ...staleQuality, position_dates: ['2026-12-03', '2026-12-11'], cash_dates: ['2026-12-11', '2026-11-27'] }} mode="warnings" />);
  const warning = screen.getByText(/Parte de la caja va hasta 14 días/);
  expect(warning).toHaveTextContent('última fecha de posiciones');
  expect(warning).toHaveTextContent('27 nov 2026');
 });
 it.each([[], ['2026-02-30'], ['2026-12-11', 'fecha inválida']])('no da por verificadas fechas no disponibles', (...dates) => {
  render(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: dates }} mode="warnings" />);
  expect(screen.getByText(/No se puede comprobar si toda la caja/)).toBeInTheDocument();
 });
 it('no confunde cartera sin caja con caja de fecha desconocida y avisa desde 7 días', () => {
  const { rerender } = render(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: [], cash_native: {} }} mode="warnings" />);
  expect(screen.queryByRole('note')).toBeNull();
  rerender(<PortfolioDataNotice quality={{ ...staleQuality, cash_dates: ['2026-12-04'] }} mode="warnings" />);
  expect(screen.getByText(/La caja va 7 días/)).toBeInTheDocument();
 });
 it('con un día de desfase no hay aviso (es el desfase habitual del bróker)', () => {
  render(<PortfolioDataNotice quality={quality} />);
  expect(screen.queryByText(/días por detrás/)).not.toBeInTheDocument();
 });
});
