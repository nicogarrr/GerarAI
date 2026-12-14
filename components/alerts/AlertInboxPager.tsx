import { ChevronLeft, ChevronRight } from 'lucide-react';

import { useT } from '@/lib/i18n/client';
import { severitySummary } from '@/lib/alerts/badge';
import { inboxSize, type AlertInboxMeta } from '@/lib/alerts/inbox';

const LABELS = {
    critical: 'alerts.triggered.groupSeverityCritical',
    high: 'alerts.triggered.groupSeverityHigh',
    medium: 'alerts.triggered.groupSeverityMedium',
    low: 'alerts.triggered.groupSeverityLow',
    info: 'alerts.triggered.groupSeverityInfo',
} as const;

const button = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-surface-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300 disabled:opacity-50 aria-pressed:border-teal-400 aria-pressed:bg-teal-950/50 aria-pressed:text-teal-200';

export default function AlertInboxPager({ page, busy, onChange }: {
    page: AlertInboxMeta;
    busy: boolean;
    onChange: (offset: number, priorityOnly: boolean) => void;
}) {
    const t = useT();
    const { offset, limit, priorityOnly, total, openCount } = page;
    const pending = openCount.critical + openCount.high;
    const size = inboxSize(page);
    const end = Math.min(offset + limit, size);
    return <>
        {openCount.open > 0 ? (
            <p className="mt-1 text-sm text-gray-300" data-testid="triggered-severity-summary">
                {t('alerts.triggered.globalSummary', {
                    count: openCount.open,
                    summary: severitySummary(openCount, (level) => t(LABELS[level])),
                })}
            </p>
        ) : null}
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            {pending > 0 && pending < total ? (
                <div className="flex flex-wrap gap-1">
                    <button className={button} type="button" disabled={busy}
                        aria-pressed={priorityOnly} onClick={() => !priorityOnly && onChange(0, true)}>
                        {t('alerts.triggered.actionableCount', { count: pending })}
                    </button>
                    <button className={button} type="button" disabled={busy}
                        aria-pressed={!priorityOnly} onClick={() => priorityOnly && onChange(0, false)}>
                        {t('alerts.triggered.allCount', { count: total })}
                    </button>
                </div>
            ) : pending > 0 ? (
                <span className="text-sm font-medium text-teal-200">
                    {t('alerts.triggered.actionableCount', { count: pending })}
                </span>
            ) : null}
            {size > limit ? (
                <nav className="flex flex-wrap items-center gap-2" aria-label={t('alerts.triggered.title')}>
                    <span className="text-sm tabular-nums text-gray-300" aria-live="polite">
                        {t('alerts.triggered.pageRange', { start: offset + 1, end, total: size })}
                    </span>
                    <button className={button} type="button" disabled={busy || offset === 0}
                        aria-label={t('alerts.triggered.previousPage')}
                        onClick={() => onChange(Math.max(offset - limit, 0), priorityOnly)}>
                        <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                    </button>
                    <button className={button} type="button" disabled={busy || end >= size}
                        aria-label={t('alerts.triggered.nextPage')} onClick={() => onChange(end, priorityOnly)}>
                        <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    </button>
                </nav>
            ) : null}
        </div>
    </>;
}
