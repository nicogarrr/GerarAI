import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';
import { ThesisWatchPanel } from '@/components/research/ThesisWatchPanel';
import TriggeredAlertEvidence from '@/components/alerts/TriggeredAlertEvidence';
import { getRecentTriggeredAlerts } from '@/lib/actions/alerts.actions';

const request = vi.hoisted(() => vi.fn());
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: (_: string, fn: () => Promise<unknown>) => fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));

const source = 'https://example.com/issuer/update';
const label = 'SEC 8-K 2026-02-11 · Lince';
const quote = 'Market recap: investors are waiting as global prices slip.';
const event = {
  id: 8, label, quote, observed_date: '2026-02-12', source_url: source,
  relation: 'retrasa', state_before: 'confirmado', state_after: 'retrasado',
};
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe.each([
  { locale: 'es', review: 'Cambio sin verificar', unchanged: 'Sin cambio de estado', evidence: 'Evidencia' },
  { locale: 'en', review: 'Unverified change', unchanged: 'No status change', evidence: 'Evidence' },
] as const)('histórico de hitos ($locale)', ({ locale, review, unchanged, evidence }) => {
  it.each(['unverified', 'unchanged', null])('ficha: %s conserva cita, fecha y procedencia', async (reading) => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    const same = reading === 'unchanged';
    const value = reading === 'unverified' ? quote : 'Lince production was delayed until May.';
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
      enabled: true, thesis_version: 3, pending_change: true,
      items: [{ id: 1, label, state: 'retrasado', kind: 'produccion', source_quote: label, needs_review: reading === 'unverified' }],
      events: [{ ...event, reading, quote: value, state_before: same ? 'retrasado' : 'confirmado' }],
    })));
    const { container } = render(<LocaleProvider locale={locale}><ThesisWatchPanel ticker="FABX" /></LocaleProvider>);
    expect(await screen.findByRole('link')).toHaveAttribute('href', source);
    expect(container).toHaveTextContent('2026-02-12');
    expect(container).toHaveTextContent(value);
    if (reading === 'unverified') {
      expect(container.querySelector('ul')).toHaveTextContent(review);
      expect(container.querySelector('ol')).toHaveTextContent(review);
      expect(container.querySelector('blockquote')).not.toHaveTextContent(evidence);
      expect(container).not.toHaveTextContent(/retrasado|delayed/i);
    } else if (same) {
      expect(container).toHaveTextContent(unchanged);
    }
    expect(container.textContent?.includes('→')).toBe(!reading);
  });

  it('sin cita: no ofrece una flecha, una cita vacía ni un cambio por incorporar', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
      enabled: true, thesis_version: 3, pending_change: true, items: [],
      events: [{ ...event, quote: null, reading: 'unverified' }],
    })));
    const { container } = render(<LocaleProvider locale={locale}><ThesisWatchPanel ticker="FABX" /></LocaleProvider>);
    expect(await screen.findByRole('link')).toHaveAttribute('href', source);
    expect(container.querySelector('ol')).toHaveTextContent(review);
    expect(container.querySelector('blockquote')).toBeNull();
    expect(container).not.toHaveTextContent('→');
    expect(container).toHaveTextContent(createTranslator(locale)('researchShared.sourceLabels.evidenceStatus.pendingReview'));
  });

  it.each(['unverified', 'unchanged'])('muestra de Alertas: %s no vuelve a ser una transición', async (reading) => {
    request.mockResolvedValueOnce([{
      id: 8, ticker: 'FABX', alert_type: 'thesis_watch', severity: 'high', status: 'open',
      title: 'FABX: hito', message: '2026-02-12 · ' + quote, source_url: source,
      channels: ['in_app'], metadata: { watch_reading: reading, watch_label: label },
    }]);
    const [item] = await getRecentTriggeredAlerts();
    const { container } = render(<TriggeredAlertEvidence item={item} t={createTranslator(locale)} locale={locale} />);
    expect(container.querySelector('p')).toHaveTextContent(reading === 'unverified' ? review : unchanged);
    expect(container.querySelector('p')).toHaveTextContent(label);
    expect(container).toHaveTextContent(quote);
    expect(container).toHaveTextContent('2026-02-12');
    expect(container.querySelector('a[href="' + source + '"]')).toBeInTheDocument();
  });
});
