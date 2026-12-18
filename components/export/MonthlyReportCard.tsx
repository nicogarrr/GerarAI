'use client';

import { useState } from 'react';

import { getMonthlyReport } from '@/lib/actions/shared-lists.actions';
import { useT } from '@/lib/i18n/client';

export function MonthlyReportCard() {
  const t = useT();
  const now = new Date();
  const [month, setMonth] = useState(
    `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`);
  // La respuesta puede llegar después de que el usuario elija otro mes.
  const [failedMonths, setFailedMonths] = useState<ReadonlySet<string>>(() => new Set());
  const [busy, setBusy] = useState(false);

  async function download() {
    if (busy || !/^\d{4}-\d{2}$/.test(month)) return;
    setBusy(true);
    const rememberFailure = () => setFailedMonths((months) => new Set(months).add(month));
    try {
      const result = await getMonthlyReport(month);
      if (!result.ok) {
        rememberFailure();
        return;
      }
      const blob = new Blob([result.data.markdown], { type: 'text/markdown' });
      const url = URL.createObjectURL(blob);
      try {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `gerarai-informe-${month}.md`;
        anchor.click();
      } finally {
        URL.revokeObjectURL(url);
      }
      setFailedMonths((months) => {
        if (!months.has(month)) return months;
        const remaining = new Set(months);
        remaining.delete(month);
        return remaining;
      });
    } catch {
      rememberFailure();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-labelledby="monthly-report-title"
      className="rounded-xl border border-gray-800 bg-surface-1 p-4"
    >
      <h2 id="monthly-report-title" className="text-base font-semibold text-gray-100">
        {t('export.monthly.title')}
      </h2>
      <p className="mt-1 text-sm text-gray-400">{t('export.monthly.description')}</p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <label className="text-sm text-gray-300">
          {t('export.monthly.monthLabel')}
          <input
            type="month" value={month}
            className="mt-1 block min-h-11 rounded-lg border border-gray-700 bg-surface-0 px-3 text-base text-gray-100 focus-visible:ring-2 focus-visible:ring-teal-400"
            onChange={(event) => setMonth(event.target.value)}
          />
        </label>
        <button
          type="button" disabled={busy} onClick={() => void download()}
          className="inline-flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
        >
          {t('export.monthly.download')}
        </button>
      </div>
      <p role="status" className="mt-2 text-sm text-gray-400 empty:hidden">{failedMonths.has(month) ? t('export.monthly.unavailable') : null}</p>
    </section>
  );
}
