'use client';

import { useEffect, useState } from 'react';
import { useFormat, useT } from '@/lib/i18n/client';
import {
    getTrackRecordSummary,
    type TrackRecordSummaryResponse,
} from '@/lib/actions/propicks-track-record.actions';

/**
 * Junto a la recomendación, no enterrado en Backtest: si aún no hay
 * historial vencido a 90 días que respalde la selección de hoy, se dice
 * en llano con el primer vencimiento. Resumen ligero (sin las filas);
 * si la lectura falla no se inventa el aviso.
 */
export default function TrackRecordNotice() {
    const t = useT();
    const { formatMarketDate, formatNumber } = useFormat();
    const [summary, setSummary] = useState<TrackRecordSummaryResponse | null>(null);

    useEffect(() => {
        let cancelled = false;
        try {
            getTrackRecordSummary()
            .then((data) => {
                if (!cancelled && data && !('error' in data)) setSummary(data);
            })
                .catch(() => undefined);
        } catch {
            // Sin resumen no se inventa el aviso.
        }
        return () => { cancelled = true; };
    }, []);

    const measured = summary?.summary_90d?.picks_measured_90d;
    const total = summary?.summary_90d?.picks_total ?? 0;
    if (!summary || measured === undefined || total <= 0) return null;
    const firstHorizon = summary.first_horizon_date ?? summary.next_horizon_date ?? null;
    const num = (v: number) => formatNumber(v, { maximumFractionDigits: 0 });
    return (
        <p
            role="note"
            data-testid="track-record-notice"
            className="mb-4 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm leading-6 text-amber-100"
        >
            {measured > 0
                ? t('propicks.trackRecord.maturedHistory', {
                    measured: num(measured), total: num(total), days: summary.horizon_days,
                })
                : firstHorizon
                    ? t('propicks.trackRecord.noMaturedHistoryNext', {
                        measured: num(measured), total: num(total),
                        days: summary.horizon_days, date: formatMarketDate(firstHorizon),
                    })
                    : t('propicks.trackRecord.noMaturedHistory', {
                        measured: num(measured), total: num(total), days: summary.horizon_days,
                    })}
        </p>
    );
}
