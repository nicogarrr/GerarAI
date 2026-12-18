import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('next/link', () => ({ default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a> }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers(),
}));
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';

const event = (id: number, over: Record<string, unknown> = {}) => ({
  id, ticker: 'ASTS', date: '2026-10-24T19:00:00Z', title: `Titular ${id}`, source: `Fuente ${id}`, url: `https://x.example/${id}`,
  event_type: 'earnings', materiality_score: 5, impact_direction: 'positive', requires_update: false, news_lane: 'empresa', archive: false, ...over,
});
const props = { hasMore: false, lane: 'empresa' as const, page: 1, portfolioTickers: [], watchlistTickers: [] };

describe('NewsEventsFlow: marca de fuente primaria', () => {
  it('marca solo regulador (T1) y empresa (T2), con aviso de clasificación automática', async () => {
    render(await NewsEventsFlow({ ...props, events: [
      event(1, { source_tier: 'tier_1_regulatory' }),
      event(2, { source_tier: 'tier_2_company' }),
      event(3, { source_tier: 'tier_3_transcript' }),
      event(4, { source_tier: 'tier_4_reputable_media' }),
      event(5, { source_tier: 'tier_5_data_provider' }),
      event(6, { source_tier: 'tier_8_social' }),
      event(7, { source_tier: 'tier_unknown' }),
      event(8, { source_tier: undefined }),
    ] }));
    const rowText = (id: number) => (screen.getByText(`Titular ${id}`).closest('tr') as HTMLElement).textContent ?? '';
    const marks = [1, 2, 3, 4, 5, 6, 7, 8].map((id) => {
      const text = rowText(id);
      return text.includes('Fuente primaria · regulador (auto)') ? 'reg' : text.includes('Fuente primaria · empresa (auto)') ? 'emp' : '-';
    });
    expect(marks).toEqual(['reg', 'emp', '-', '-', '-', '-', '-', '-']);
    expect(screen.queryAllByText(/Fuente primaria/)).toHaveLength(2);
    // Sin tier primario no se monta ningun chip: solo los 2 spans con el aviso (title), ninguno vacio.
    expect(document.querySelectorAll('span[title^="Clasificación automática"]')).toHaveLength(2);
    expect(Array.from(document.querySelectorAll('span[title^="Clasificación automática"]')).every((n) => (n.textContent ?? '').trim() !== '')).toBe(true);
    // El matiz es visible en tactil, no solo en el title.
    expect(screen.getAllByText(/\(auto\)/)).toHaveLength(2);
    expect(screen.getByText('Fuente primaria · regulador (auto)')).toHaveAttribute('title', expect.stringMatching(/Clasificación automática.*no es una verificación editorial/));
  });

  it('va junto al nombre de la fuente de su propia fila', async () => {
    render(await NewsEventsFlow({ ...props, events: [event(1, { source_tier: 'tier_1_regulatory', source: 'SEC EDGAR' })] }));
    const chip = screen.getByText('Fuente primaria · regulador (auto)');
    expect(chip.parentElement?.textContent).toContain('SEC EDGAR');
  });
});

describe('NewsEventsFlow: fuente primaria sin medio nombrado', () => {
  it('sin nombre de fuente no hay chip que contradiga el N/D de la fila', async () => {
    render(await NewsEventsFlow({ ...props, events: [event(1, { source_tier: 'tier_1_regulatory', source: '' })] }));
    expect(screen.queryByText(/Fuente primaria/)).toBeNull();
  });
});
