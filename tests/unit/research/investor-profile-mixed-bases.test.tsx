import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import messages from '@/lib/i18n/messages/es/research.json';
import Page from '@/app/(root)/comunidad/inversor/[username]/page';

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({}) }));
vi.mock('next/link', () => ({ default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => <a href={href} className={className}>{children}</a> }));
vi.mock('@/components/research/InvestorProfilePanel', () => ({ InvestorProfileActions: ({ canCopy }: { canCopy: boolean }) => <button>{canCopy ? 'Copiar cartera' : 'Seguir'}</button> }));
vi.mock('@/lib/actions/investor-profile.actions', () => ({ getInvestorProfile: async () => ({
  ok: true, data: {
    username: 'inversor_demo', bio: '', mine: false, following: false, followers: 0, following_count: 0, portfolio_public: true,
    portfolio: { items: [], note: '', weights_unavailable_reason: 'mixed_valuation_bases' }, theses: [], lists: [], updated_at: '2026-12-15T10:00:00Z',
  },
}) }));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string, vars: Record<string, string> = {}) => key.split('.').slice(1).reduce<unknown>((obj, part) => (obj as Record<string, unknown>)[part], messages)?.toString().replace(/\{(\w+)\}/g, (_, name) => vars[name] ?? '') ?? key,
  getFormat: async () => ({ formatNumber: (value: number) => String(value), formatUserDateTime: () => '15 dic 2026, 10:00' }),
}));

describe('mixed valuation bases route rendering', () => {
  it('renders explicit availability, without a copy action', async () => {
    const markup = renderToStaticMarkup(await Page({ params: Promise.resolve({ username: 'inversor_demo' }) }));
    expect(markup).toContain(messages.investorProfile.portfolioMixedBases);
    expect(markup).not.toContain('Copiar cartera');
  });
});
