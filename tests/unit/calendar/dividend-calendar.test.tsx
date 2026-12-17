import { render, screen, within } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/calendar/dividendos';
vi.mock('next/navigation', () => ({ usePathname: () => pathname }));
vi.mock('next/link', () => ({
  useLinkStatus: () => ({ pending: false }),
  default: ({ children, ...props }: React.ComponentProps<'a'>) => <a {...props} data-next-link>{children}</a>,
}));
vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => new Headers(),
}));
vi.mock('@/components/calendar/CompanyLogo', () => ({
  CompanyLogo: ({ ticker }: { ticker: string }) => <span data-testid="logo">{ticker}</span>,
}));

import { CalendarTabs } from '@/components/calendar/CalendarTabs';
import { DividendCalendarEvents } from '@/components/calendar/DividendCalendarEvents';
import type { DividendCalendar } from '@/lib/actions/catalysts.actions';

const calendar: DividendCalendar = {
  status: 'ok',
  desde: '2026-12-01',
  hasta: '2026-12-07',
  count: 2,
  errors: [],
  events: [
    {
      symbol: 'AAPL',
      company: 'Apple Inc.',
      date: '2026-12-02',
      ex_date: '12/02/2026',
      payment_date: '2026-12-12',
      record_date: null,
      amount: 0.25,
    },
    {
      symbol: 'MSFT',
      company: null,
      date: '2026-12-02',
      ex_date: '12/02/2026',
      payment_date: null,
      record_date: null,
      amount: null,
    },
  ],
};

beforeEach(() => {
  pathname = '/calendar/dividendos';
});

describe('CalendarTabs: Dividendos', () => {
  it('activa solo Dividendos en su ruta y solo Catalizadores al volver a /calendar', () => {
    const { rerender } = render(<CalendarTabs />);
    const nav = within(screen.getByRole('navigation', { name: 'Calendarios' }));
    const active = nav.getByRole('link', { current: 'page' });
    expect(active).toHaveAccessibleName('Dividendos');
    expect(active).toHaveAttribute('href', '/calendar/dividendos');
    expect(nav.getByRole('link', { name: 'Catalizadores' })).not.toHaveAttribute('aria-current');

    pathname = '/calendar';
    rerender(<CalendarTabs />);
    expect(nav.getByRole('link', { current: 'page' })).toHaveAccessibleName('Catalizadores');
    expect(nav.getByRole('link', { name: 'Dividendos' })).not.toHaveAttribute('aria-current');
  });
});

describe('DividendCalendarEvents', () => {
  it('agrupa por dia, enlaza a la ficha y muestra importe o ausencia declarada', async () => {
    render(await DividendCalendarEvents({ calendar }));

    const headings = screen.getAllByRole('heading', { level: 2 });
    expect(headings).toHaveLength(1);
    expect(headings[0]).toHaveTextContent(/2 de diciembre/);

    expect(screen.getByRole('link', { name: 'AAPL' })).toHaveAttribute('href', '/research/AAPL');
    expect(screen.getByText('Apple Inc.')).toBeVisible();
    expect(screen.getByText('0,25 por acción')).toBeVisible();
    expect(screen.getByText('Pago: 12 dic 2026')).toBeVisible();
    // La fuente y la ausencia de importe viven en la viñeta (i) de la cabecera, no por fila.
    expect(screen.queryByText('NASDAQ (calendario público)')).toBeNull();
    expect(screen.getByText('Empresa sin nombre en la fuente')).toBeVisible();
    expect(screen.queryByText('Importe no publicado por la fuente')).toBeNull();
  });

  it('el enlace a la ficha mide 44px en 375px y se relaja en escritorio (tokens exactos)', async () => {
    render(await DividendCalendarEvents({ calendar }));
    const tokens = (screen.getByRole('link', { name: 'AAPL' }).getAttribute('class') ?? '').split(/\s+/);
    expect(tokens).toContain('min-h-11');
    expect(tokens).toContain('sm:min-h-0');
  });

  it('un calendario degradado y vacío lo declara en el cuerpo, sin abrir la (i), con reintento que conserva el rango', async () => {
    render(await DividendCalendarEvents({
      calendar: { ...calendar, status: 'partial', count: 0, events: [] },
    }));
    // Sin openInfoTips(): el aviso no puede vivir solo en la viñeta o el
    // cuerpo queda en blanco (causa raíz del Calendario 2,5).
    expect(screen.getByRole('status')).toHaveTextContent('la lista puede estar incompleta');
    expect(screen.queryByText('Sin dividendos publicados por NASDAQ en este rango.')).toBeNull();
    const retry = screen.getByRole('link', { name: 'Reintentar' });
    expect(retry).toHaveAttribute('href', '/calendar/dividendos?desde=2026-12-01&hasta=2026-12-07');
    expect(retry).not.toHaveAttribute('data-next-link'); // la misma URL debe volver a pedir el documento
  });

  it('avisa de la copia guardada y del rango sin eventos', async () => {
    const view = render(await DividendCalendarEvents({
      calendar: { ...calendar, status: 'ok', count: 0, events: [], stale_days: ['2026-12-02'] },
    }));
    openInfoTips();

    const status = screen.getByRole('status');
    expect(status).toHaveTextContent(/Copia guardada de 2 dic/);
    expect(within(view.container).getByText('Sin dividendos publicados por NASDAQ en este rango.')).toBeVisible();
  });
});
