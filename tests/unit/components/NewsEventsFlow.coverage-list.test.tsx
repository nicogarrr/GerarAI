import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('next/link', () => ({ default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a> }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers(),
}));
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';

const event = (over: Record<string, unknown> = {}) => ({
  id: 1, ticker: 'ASTS', date: '2026-10-24T19:00:00Z', title: 'Titular', source: 'Reuters', url: 'https://reuters.example/a',
  event_type: 'earnings', materiality_score: 5, impact_direction: 'positive', requires_update: false, news_lane: 'empresa', archive: false, ...over,
});
const props = { hasMore: false, lane: 'empresa' as const, page: 1, portfolioTickers: [], watchlistTickers: [] };

describe('NewsEventsFlow: lista de fuentes de la misma historia', () => {
  it('lista cada medio con su enlace y su titular, con objetivo táctil de 44 px', async () => {
    render(await NewsEventsFlow({ ...props, events: [event({
      coverage_count: 3,
      coverage: [
        { source: 'Bloomberg', url: 'https://bloomberg.example/b', title: 'Titular B' },
        { source: 'Expansión', url: 'https://expansion.example/c', title: 'Titular C' },
      ],
    })] }));
    const box = screen.getByTestId('news-coverage-list');
    expect(within(box).getByText('También publicado por')).toBeInTheDocument();
    const links = within(box).getAllByRole('link');
    expect(links.map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['Bloomberg', 'https://bloomberg.example/b'],
      ['Expansión', 'https://expansion.example/c'],
    ]);
    for (const a of links) {
      expect(a.className).toMatch(/\bmin-h-11\b/);
      expect(a.getAttribute('target')).toBe('_blank');
      expect(a.getAttribute('rel')).toBe('noreferrer');
    }
    expect(within(box).getByText('Titular B')).toBeInTheDocument();
    expect(within(box).getByText('Titular C')).toBeInTheDocument();
    expect(screen.getByText('3 fuentes')).toBeInTheDocument();
  });

  it('una URL no http(s) o ausente nombra la fuente sin enlace', async () => {
    render(await NewsEventsFlow({ ...props, events: [event({
      coverage_count: 3,
      coverage: [
        { source: 'Malo', url: 'javascript:alert(1)' },
        { source: 'SinUrl', url: null },
      ],
    })] }));
    const box = screen.getByTestId('news-coverage-list');
    expect(within(box).queryAllByRole('link')).toHaveLength(0);
    expect(within(box).getByText('Malo')).toBeInTheDocument();
    expect(within(box).getByText('SinUrl')).toBeInTheDocument();
  });

  it('sin cobertura (null, ausente o vacía) no hay lista', async () => {
    for (const coverage of [null, undefined, []]) {
      // Aun con contador, sin filas no se pinta una caja vacia.
      const { unmount } = render(await NewsEventsFlow({ ...props, events: [event({ coverage, coverage_count: 3 })] }));
      expect(screen.queryByTestId('news-coverage-list')).toBeNull();
      unmount();
    }
  });

  it('conserva el orden recibido, también con la misma fuente repetida', async () => {
    render(await NewsEventsFlow({ ...props, events: [event({
      coverage_count: 4,
      coverage: [
        { source: 'B', url: 'https://b.example/1' },
        { source: 'A', url: 'https://a.example/2' },
        { source: 'B', url: 'https://b.example/3' },
      ],
    })] }));
    const hrefs = within(screen.getByTestId('news-coverage-list')).getAllByRole('link').map((a) => a.getAttribute('href'));
    expect(hrefs).toEqual(['https://b.example/1', 'https://a.example/2', 'https://b.example/3']);
  });

  it('la republicación exacta no se lista dos veces en el desplegable', async () => {
    const copia = { source: 'Yahoo', url: 'https://yahoo.example/1', title: 'Titular Y', ticker: 'T' };
    render(await NewsEventsFlow({ ...props, events: [event({
      coverage_count: 3,
      coverage: [copia, { ...copia }],
    })] }));
    const box = screen.getByTestId('news-coverage-list');
    expect(within(box).getAllByRole('link')).toHaveLength(1);
    expect(within(box).getAllByText('Titular Y')).toHaveLength(1);
    // La atribución de la copia (socio del acuerdo) se conserva.
    expect(within(box).getByText(/· T/)).toBeInTheDocument();
  });
});
