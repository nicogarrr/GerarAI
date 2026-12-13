import { Skeleton } from '@/components/ui/skeleton';
import { TimedFallback } from '@/components/ui/degraded-state';
import type { TranslateFn } from '@/lib/i18n/translate';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';

export function DiscoverPending({ title, t, inline = false }: { title: string; t: TranslateFn; inline?: boolean }) {
    return (
        <TimedFallback
            description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
            retryLabel={t('common.actions.retry')}
            title={`${title}: ${t('ui.system.timedOutTitle')}`}
            skeleton={
                <div role="status" aria-busy="true" className={inline ? 'py-2' : 'rounded-xl border border-gray-700/60 bg-surface-1 p-5'}>
                    <p className={inline ? 'text-sm text-gray-400' : 'text-xl font-semibold text-gray-100'}>
                        {title}<span className="sr-only">: {t('common.states.loading')}</span>
                    </p>
                    <Skeleton aria-hidden="true" className="mt-2 h-4 w-2/3 max-w-80" />
                </div>
            }
        />
    );
}
