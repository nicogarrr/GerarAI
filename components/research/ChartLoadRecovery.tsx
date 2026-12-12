'use client';

import { useT } from '@/lib/i18n/client';
import { reloadPage } from '@/lib/reload-page';

export default function ChartLoadRecovery() {
    const t = useT();
    return (
        <div className="flex h-full min-w-0 flex-col items-center justify-center gap-3 p-4 text-center">
            <p className="text-sm text-gray-300" role="status">{t('research.chart.chartError')}</p>
            <button type="button" className="min-h-11 max-w-full rounded-lg border border-gray-700 px-4 text-sm text-teal-300 hover:bg-surface-2" onClick={reloadPage}>
                {t('research.chart.reloadPage')}
            </button>
        </div>
    );
}
