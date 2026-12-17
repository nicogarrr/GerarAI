import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Server component asíncrono: el locale sale de la cookie gerarai_locale.
const cookie = vi.hoisted(() => ({ locale: 'en' as string | undefined }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: (name: string) => (name === 'gerarai_locale' && cookie.locale ? { value: cookie.locale } : undefined) }),
    headers: async () => ({ get: () => null }),
}));
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import { TtmPanel } from '@/components/research/TtmPanel';
import { createTranslator } from '@/lib/i18n/translate';
import type { ResearchTtm } from '@/lib/research/ttm-display';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { KeyStats } from '@/lib/research/key-stats';

type Props = Parameters<typeof QuickGlancePanel>[0];
const analysts: AnalystTargets = { status: 'available', currency: 'USD', consensus: { mean: 630 }, rows: [], symbol: 'TEST', source: 'Yahoo', fetched_at: 1796976000 };
const keyStats: KeyStats = {
    symbol: 'TEST',
    fetched_at: 0,
    currency: 'USD',
    range_52w: { low: 406.48, high: 512.78, source: 'Cierres diarios guardados en GerarAI', sessions: 250 },
    next_earnings: null,
    ex_dividend: { date: '2026-11-19', upcoming: true, source: 'Yahoo Finance (no oficial)' },
    beta: null,
} as unknown as KeyStats;
const props: Props = {
    ticker: 'TEST', currency: 'USD', model: null, analysts, livePrice: 336.56, liveCurrency: 'USD',
    shareCapital: null, credibility: null, moatScore: null, keyStats,
};

// E2E local (4-nov-2026, /research/MSFT en inglés): el vistazo rápido salía
// «Upside to mean: +87,2 %», «Mean 630,00 US$», «19 nov 2026» y
// «406,48 US$ – 512,78 US$»: textos en inglés con cifras y fechas en castellano.
// UBER retest 15-dic: escenario del modelo y consenso de analistas van
// plegados tras «Reconciliación»; se abre el pliegue antes de leerlos.
const expandReconciliation = () => {
    const details = screen.getByTestId('glance-reconciliation');
    const summary = details.querySelector('summary');
    // Sin apertura artificial: exige summary y solo click; si el pliegue no
    // abre de verdad, las aserciones siguientes fallan (comportamiento roto).
    if (!summary) throw new Error('glance-reconciliation sin summary accionable');
    fireEvent.click(summary);
    expect(details).toHaveAttribute('open');
};

describe('QuickGlancePanel: cifras y fechas con el idioma activo', () => {
    it('en inglés', async () => {
        cookie.locale = 'en';
        const { container } = render(await QuickGlancePanel(props));
        const text = container.textContent ?? '';
        // El recorrido del consenso vive plegado tras «Reconciliation» (15-dic).
        expandReconciliation();
        expect(screen.getByText('Upside to mean: +87.2% vs $336.56')).toBeVisible();
        expect(text).toContain('$630.00');
        expect(text).toContain('$336.56 – $512.78');
        expect(text).toMatch(/Nov 19, 2026|19 Nov 2026/);
        expect(text).not.toMatch(/US\$|87,2|630,00|nov 2026/);
    });

    it('en castellano sigue igual', async () => {
        cookie.locale = undefined;
        const { container } = render(await QuickGlancePanel(props));
        const text = container.textContent ?? '';
        expect(text).toMatch(/\+87,2\s?%/);
        expect(text).toMatch(/630,00\s?US\$/);
        expect(text).toContain('19 nov 2026');
    });
});


describe('Vistazo no calcula con una unidad TTM que Research no puede verificar', () => {
    it.each(['es', 'en'] as const)('%s: mantiene el hecho en Finanzas, no el BPA, PER o payout canónicos', async (locale) => {
        cookie.locale = locale;
        const t = createTranslator(locale);
        const ttm: ResearchTtm = { ticker: 'FIXTURE', as_of: '2026-09-30', formula: '', metrics: [{
            metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL', unit: 'XYZ/share', value: '3.10', period_end: '2026-09-30', label: '',
        }] };
        const panel = await QuickGlancePanel({ ...props, ticker: 'FIXTURE', currency: 'XYZ',
            liveCurrency: 'XYZ', livePrice: 62, analysts: null, ttm,
            keyStats: { ...keyStats, currency: 'XYZ', dividend_rate: 1, provider_payout_ratio: 0.45 } });
        render(<>{panel}<TtmPanel locale={locale} ttm={ttm} /></>);
        expect(screen.queryByText(t('research.glance.peLabel'))).not.toBeInTheDocument();
        expect(screen.queryByText(t('research.glance.epsLabel'))).not.toBeInTheDocument();
        expect(screen.queryByText(t('research.glance.payoutNote', { pct: locale === 'es' ? '32,3 %' : '32.3%' }))).not.toBeInTheDocument();
        expect(screen.getByText(t('research.monetaryUnitUnverified'))).toBeVisible();
        expect(screen.getByText(locale === 'es' ? '3,1' : '3.1')).toBeVisible();
    });
});
