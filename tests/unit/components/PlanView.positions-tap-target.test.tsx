import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('@/lib/actions/plan.actions', () => ({ getPlan: vi.fn(), getPlanContributions: vi.fn(), getPlanDrift: vi.fn() }));
vi.mock('next/link', () => ({ default: ({ href, children, ...rest }: React.ComponentProps<'a'>) => <a href={href} {...rest}>{children}</a> }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh() {}, push() {} }),
    usePathname: () => '/plan',
    useSearchParams: () => new URLSearchParams(),
}));

import PlanView from '@/components/plan/PlanView';

const plan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 300, start_date: '2026-01-01', horizon_years: 25, target_allocations: [] };
const drift = { current_weights: { 'ticker:AAPL': 0.5 }, deviations: [], suggestions: [] };

describe('PlanView: chips de posiciones como objetivo tactil', () => {
    // Medido en prod a 375 px (29-nov-2026): los chips enlazaban con solo
    // 34-36 px de alto (px-3 py-1.5 sin expansion de area de toque).
    it('cada chip de ticker alcanza 44px de alto en movil', () => {
        const markup = renderToStaticMarkup(
            <PlanView initialPlan={plan} initialContributions={[]} initialDrift={drift} />,
        );
        const chip = markup.match(/<a[^>]*href="\/research\/AAPL"[^>]*>/)?.[0] ?? '';
        expect(chip).not.toBe('');
        expect(chip).toContain('max-sm:min-h-11');
        expect(chip).toContain('inline-flex');
        expect(chip).toContain('items-center');
    });
});
