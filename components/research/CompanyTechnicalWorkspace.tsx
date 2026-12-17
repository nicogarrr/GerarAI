'use client';

import { useEffect, useState, type ComponentType } from 'react';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { useT } from '@/lib/i18n/client';
import ChartLoadRecovery from './ChartLoadRecovery';
import { CHART_LOAD_LIMIT_MS, loadTechnicalChart } from './technical-chart-chunks';

type ChartProps = { snapshot: CompanyMarketSnapshot; defaultRange?: '1D' | '5D' | '1M' | '1A'; defaultChartType?: 'line' | 'candles'; headerQuote?: ExtendedQuote | null };
type ChartState = { kind: 'loading' | 'failed' } | { kind: 'ready'; Chart: ComponentType<ChartProps> };

export function CompanyTechnicalWorkspace(props: ChartProps) {
    const t = useT();
    const [state, setState] = useState<ChartState>({ kind: 'loading' });
    useEffect(() => {
        let live = true;
        const timer = setTimeout(() => {
            live = false;
            setState({ kind: 'failed' });
        }, CHART_LOAD_LIMIT_MS);
        void loadTechnicalChart().then(
            ({ default: Chart }) => { if (live) { clearTimeout(timer); setState({ kind: 'ready', Chart }); } },
            () => { if (live) { clearTimeout(timer); setState({ kind: 'failed' }); } },
        );
        return () => { live = false; clearTimeout(timer); };
    }, []);
    if (state.kind === 'ready') return <state.Chart {...props} />;
    const frame = 'h-[400px] rounded-xl border border-gray-800 bg-surface-1';
    if (state.kind === 'failed') return <div className={frame}><ChartLoadRecovery /></div>;
    return (
        <div className={`${frame} flex flex-col justify-end gap-3 p-4`} role="status" aria-label={t('research.chart.loadingAria')}>
            <p className="text-sm text-gray-400">{t('research.chart.loadingAria')}</p>
            <div aria-hidden="true" className="flex h-56 animate-pulse items-end gap-2">
                {[35, 55, 45, 70, 60, 85, 75, 95].map((h, i) => <div className="flex-1 rounded-t bg-gray-800" key={i} style={{ height: `${h}%` }} />)}
            </div>
            <div aria-hidden="true" className="h-3 w-full animate-pulse rounded bg-gray-800" />
        </div>
    );
}
