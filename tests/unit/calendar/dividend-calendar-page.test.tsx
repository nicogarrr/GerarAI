import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
const getDividendCalendar = vi.fn();
vi.mock('@/lib/actions/catalysts.actions', () => ({
  getDividendCalendar: (...args: unknown[]) => getDividendCalendar(...args),
}));
// La lista asincrona se prueba en dividend-calendar.test.tsx; aqui se monta un
// stub sincrono para poder probar la pagina (cabecera, rango y enlaces).
vi.mock('@/components/calendar/DividendCalendarEvents', () => ({
  DividendCalendarEvents: () => <p>lista de dividendos</p>,
}));

import DividendCalendarPage from '@/app/(root)/calendar/dividendos/page';
import type { DividendCalendar } from '@/lib/actions/catalysts.actions';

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

    expect(getDividendCalendar).toHaveBeenCalledWith({ desde: undefined, hasta: undefined });
    expect(screen.getByRole('heading', { name: 'Dividendos del mercado' })).toBeVisible();
    expect(screen.getByText(/Del 1 dic 2026 al 7 dic 2026/)).toBeVisible();
    expect(screen.getByText(/Alcance: todo el mercado de EE. UU./)).toBeVisible();
    expect(screen.getByText('lista de dividendos')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Suscripción ICS' })).toHaveAttribute('href', '/calendar/suscripcion');
    expect(screen.getByRole('link', { name: 'Ver catalizadores de tu cartera' })).toHaveAttribute('href', '/calendar');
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
});
