'use client';

import { useState } from 'react';

import { getMonthlyReport } from '@/lib/actions/shared-lists.actions';
import { useT } from '@/lib/i18n/client';

export function MonthlyReportCard() {
  const t = useT();
  const now = new Date();
  const [month, setMonth] = useState(
    `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function download() {
    if (busy || !/^\d{4}-\d{2}$/.test(month)) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await getMonthlyReport(month);
      if (!result.ok) {
        setNotice(t('export.monthly.unavailable'));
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
    } catch {
      setNotice(t('export.monthly.unavailable'));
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
      <p role="status" className="mt-2 text-sm text-gray-400 empty:hidden">{notice}</p>
    </section>
  );
}
