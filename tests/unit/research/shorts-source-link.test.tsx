import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import ShortsPage from '@/app/(root)/research/[ticker]/shorts/page';
import { getPublicShorts } from '@/lib/actions/public-shorts.actions';
import { createFormatters } from '@/lib/format';

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/lib/actions/public-shorts.actions', () => ({ getPublicShorts: vi.fn(), refreshPublicShorts: vi.fn() }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key, getFormat: async () => createFormatters('es') }));

vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));

it.each([['ftp://example.test/filing', false], ['https://example.test/filing', true]])('publishes only a web source link: %s', async (url, valid) => {
    vi.mocked(getPublicShorts).mockResolvedValue({ ticker: 'EX', status: 'ok', fetched_at: null, reason: null, data: { source: 'FINRA', source_url: url, note: '' } });
    render(await ShortsPage({ params: Promise.resolve({ ticker: 'EX' }), searchParams: Promise.resolve({}) }));
    const label = 'research.publicShorts.officialSource';
    if (valid) expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', url);
    else {
        expect(screen.queryByRole('link', { name: label })).not.toBeInTheDocument();
        expect(screen.getByText(label)).toBeVisible();
    }
});
