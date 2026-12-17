import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => new Headers(),
}));
const getDividendCalendar = vi.fn();
vi.mock('@/lib/actions/catalysts.actions', () => ({
  getDividendCalendar: (...args: unknown[]) => getDividendCalendar(...args),
}));
// La lista asincrona se prueba en dividend-calendar.test.tsx; aqui se monta un
// stub sincrono para poder probar la pagina (cabecera, rango y enlaces).
vi.mock('@/components/calendar/DividendCalendarEvents', () => ({
  DividendCalendarEvents: () => <p>lista de dividendos</p>,
}));
vi.mock('@/components/system/BackendOffline', () => ({
  default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Backend offline</a>,
}));
vi.mock('@/components/research/ResearchRateLimited', () => ({
  default: ({ waitSeconds }: { waitSeconds: number }) => <p>reintento en {waitSeconds} s</p>,
}));

import DividendCalendarPage, { generateMetadata } from '@/app/(root)/calendar/dividendos/page';
import type { DividendCalendar } from '@/lib/actions/catalysts.actions';
import { AppError } from '@/lib/types/errors';

const calendar: DividendCalendar = {
  status: 'ok',
  desde: '2026-12-01',
  hasta: '2026-12-07',
  count: 2,
  errors: [],
  events: [],
};

beforeEach(() => {
  getDividendCalendar.mockReset();
});

describe('Dividend calendar page', () => {
  it('muestra rango, alcance y enlaces a suscripcion y catalizadores', async () => {
    getDividendCalendar.mockResolvedValueOnce(calendar);

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));
    openInfoTips();

    expect(getDividendCalendar).toHaveBeenCalledWith({ desde: undefined, hasta: undefined });
    expect(screen.getByRole('heading', { name: 'Dividendos del mercado' })).toBeVisible();
    expect(screen.getAllByText(/Del 1 dic 2026 al 7 dic 2026/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Alcance: todo el mercado de EE. UU./)).toBeVisible();
    expect(screen.getByText('lista de dividendos')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Suscripción ICS' })).toHaveAttribute('href', '/calendar/suscripcion');
    expect(screen.getByRole('link', { name: 'Ver catalizadores de tu cartera' })).toHaveAttribute('href', '/calendar');
  });

  it('los campos de fecha miden 44px y 16px en móvil (sin zoom de iOS, tokens exactos)', async () => {
    getDividendCalendar.mockResolvedValueOnce(calendar);

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    for (const id of ['dividends-desde', 'dividends-hasta']) {
      const tokens = (document.getElementById(id)?.getAttribute('class') ?? '').split(/\s+/);
      expect(tokens).toContain('min-h-11');
      expect(tokens).toContain('text-base');
      expect(tokens).toContain('sm:text-sm');
    }
  });

  it('un rango valido se envia tal cual al backend', async () => {
    getDividendCalendar.mockResolvedValueOnce(calendar);

    render(await DividendCalendarPage({
      searchParams: Promise.resolve({ desde: '2026-12-03', hasta: '2026-12-09' }),
    }));

    expect(getDividendCalendar).toHaveBeenCalledWith({ desde: '2026-12-03', hasta: '2026-12-09' });
  });

  it('un rango invalido se declara y se consulta el rango por defecto', async () => {
    getDividendCalendar.mockResolvedValueOnce(calendar);

    render(await DividendCalendarPage({
      searchParams: Promise.resolve({ desde: '2026-01-01', hasta: '2026-03-01' }),
    }));

    expect(getDividendCalendar).toHaveBeenCalledWith({ desde: undefined, hasta: undefined });
    expect(screen.getByRole('status')).toHaveTextContent('entre 1 y 31 días');
  });

  it('si el backend no responde declara la caída con enlace de reintento', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('backend apagado', 'EXTERNAL_API_ERROR', 502));

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole('link', { name: 'Backend offline' })).toHaveAttribute('href', '/calendar/dividendos');
  });

  it('un error de transporte conserva el rango válido al reintentar', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('backend apagado', 'EXTERNAL_API_ERROR', 502));
    render(await DividendCalendarPage({
      searchParams: Promise.resolve({ desde: '2026-12-03', hasta: '2026-12-09', ignore: 'not-a-filter' }),
    }));
    expect(getDividendCalendar).toHaveBeenCalledExactlyOnceWith({ desde: '2026-12-03', hasta: '2026-12-09' });
    expect(screen.getByRole('link', { name: 'Backend offline' })).toHaveAttribute(
      'href', '/calendar/dividendos?desde=2026-12-03&hasta=2026-12-09',
    );
  });

  it.each([
    { desde: ['2026-12-01', '2026-12-02'], hasta: ['2026-12-03', '2026-12-04'] },
    { desde: '', hasta: '' },
  ])('un filtro enviado pero ambiguo declara el rango por defecto: %j', async (searchParams) => {
    getDividendCalendar.mockResolvedValueOnce(calendar);
    render(await DividendCalendarPage({ searchParams: Promise.resolve(searchParams) }));
    expect(getDividendCalendar).toHaveBeenCalledExactlyOnceWith({ desde: undefined, hasta: undefined });
    expect(screen.getByRole('status')).toHaveTextContent('entre 1 y 31 días');
  });

  it('un rango inválido no se copia al reintento de transporte', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('backend apagado', 'EXTERNAL_API_ERROR', 502));
    render(await DividendCalendarPage({ searchParams: Promise.resolve({ desde: '2026-02-30', hasta: '2026-03-03' }) }));
    expect(screen.getByRole('link', { name: 'Backend offline' })).toHaveAttribute('href', '/calendar/dividendos');
  });

  it('un 429 muestra la pantalla de reintento con espera, no la de backend caído', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('rate limited', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 120 }));

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByText('reintento en 120 s')).toBeVisible();
    expect(screen.queryByText('Backend offline')).not.toBeInTheDocument();
  });

  it('un 429 sin Retry-After espera el mínimo de 60 s (la ventana del gate)', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('rate limited', 'RESEARCH_API_ERROR', 429, {}));

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByText('reintento en 60 s')).toBeVisible();
  });

  it('un 4xx del backend no se disfraza de caída: se propaga', async () => {
    getDividendCalendar.mockRejectedValueOnce(new AppError('petición mala', 'RESEARCH_API_ERROR', 400));

    await expect(DividendCalendarPage({ searchParams: Promise.resolve({}) })).rejects.toThrow('petición mala');
  });

  it('degradado y vacío no afirma «0 dividendos» en cabecera', async () => {
    getDividendCalendar.mockResolvedValueOnce({ ...calendar, status: 'unavailable', count: 0 });

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    expect(screen.queryByText(/^0 dividendos$/)).not.toBeInTheDocument();
    expect(screen.getByText('lista de dividendos')).toBeVisible();
  });

  it('degradado con eventos sí muestra el contador', async () => {
    getDividendCalendar.mockResolvedValueOnce({ ...calendar, status: 'partial', count: 2 });

    render(await DividendCalendarPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByText(/^2 dividendos$/)).toBeVisible();
  });

  it('la metadata sale del diccionario', async () => {
    const meta = await generateMetadata();
    expect(meta.title).toBe('Dividendos | Calendarios');
    expect(meta.description).toContain('NASDAQ');
  });
});
