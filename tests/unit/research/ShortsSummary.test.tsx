import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import ShortsSummary from '@/components/research/ShortsSummary';
import { getPublicShorts, refreshPublicShorts } from '@/lib/actions/public-shorts.actions';

const context = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));
vi.mock('@/lib/actions/public-shorts.actions', () => ({ getPublicShorts: vi.fn(), refreshPublicShorts: vi.fn() }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => createTranslator(context.locale), getFormat: async () => createFormatters(context.locale) }));

describe('ShortsSummary without persisted data', () => {
  it.each([
    ['es', 'Ver cortos de BRK/B (puedes actualizar la fuente allí)', 'Actualizar fuente'],
    ['en', 'View short positions for BRK/B (refresh the source there)', 'Refresh source'],
  ] as const)('renders one navigation link, not a refresh action (%s)', async (locale, link, refresh) => {
    context.locale = locale;
    vi.mocked(getPublicShorts).mockResolvedValue({ ticker: 'BRK/B', status: 'empty', fetched_at: null, reason: null, data: null });
    render(await ShortsSummary({ ticker: 'BRK/B' }));
    expect(screen.getByRole('link', { name: link })).toHaveAttribute('href', '/research/BRK%2FB/shorts');
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.queryByRole('button', { name: refresh })).not.toBeInTheDocument();
    expect(refreshPublicShorts).not.toHaveBeenCalled();
  });
});
