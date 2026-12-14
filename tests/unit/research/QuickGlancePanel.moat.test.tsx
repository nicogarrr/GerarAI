import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import type { MoatScoreMetric } from '@/lib/actions/research.actions';
import type { KeyStats } from '@/lib/research/key-stats';

type Props = Parameters<typeof QuickGlancePanel>[0];

const base: Props = {
    ticker: 'TEST',
    currency: 'USD',
    model: null,
    analysts: null,
    livePrice: null,
    shareCapital: null,
    credibility: null,
    moatScore: null,
};

const stats = (over: Partial<KeyStats> = {}): KeyStats => ({
    symbol: 'TEST',
    adr_ratio_unknown: false,
    fetched_at: 0,
    currency: 'USD',
    range_52w: null,
    next_earnings: null,
    ex_dividend: null,
    beta: { value: 1.2, source: 'Yahoo Finance (no oficial)' },
    ...over,
});

const moat = (trace: Record<string, unknown>): MoatScoreMetric => ({
    metric: 'quality_moat_score_v2',
    value: trace.score ?? 0,
    status: 'ok',
    as_of: '2026-11-30',
    calculation_trace: trace,
} as unknown as MoatScoreMetric);

describe('QuickGlancePanel · marco de foso', () => {
    it('muestra criterios superados, no una nota sobre 100', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats(),
            moatScore: moat({ score: 7, checks_evaluable: 8, checks_total: 8, score_comparable: true }),
        }));

        expect(screen.getByText('Calidad financiera (marco de foso)')).toBeVisible();
        expect(screen.getByText('7/8')).toBeVisible();
        expect(screen.getByText('criterios superados de 8')).toBeVisible();
        expect(screen.queryByText('7/100')).toBeNull();
    });

    it('un perfil no comparable no se pinta como 0/100', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats(),
            moatScore: moat({ score: 0, checks_evaluable: 0, checks_total: 8, score_comparable: false }),
        }));

        expect(screen.queryByText('Calidad financiera (marco de foso)')).toBeNull();
        expect(screen.queryByText('0/100')).toBeNull();
    });

    it('un perfil no comparable con criterios evaluables tampoco se pinta', async () => {
        // Mata el mutante que quita la guarda `score_comparable !== false`:
        // con checks evaluables, sin la guarda saldría «5/8».
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats(),
            moatScore: moat({ score: 5, checks_evaluable: 8, checks_total: 8, score_comparable: false }),
        }));

        expect(screen.queryByText('Calidad financiera (marco de foso)')).toBeNull();
        expect(screen.queryByText('5/8')).toBeNull();
    });

    it('sin campos nuevos, cuenta los checks persistidos y excluye los no evaluables', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats(),
            moatScore: moat({ checks: [{ passed: true }, { passed: false }, { passed: null }], score_comparable: true }),
        }));

        expect(screen.getByText('1/2')).toBeVisible();
        expect(screen.getByText('criterios superados de 3')).toBeVisible();
    });
});
