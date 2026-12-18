'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';

import { useFormat, useT } from '@/lib/i18n/client';
import { AdvancedDetail, BeginnerNote, useExperienceMode } from '@/components/ui/experience-mode';

export type TrackRecordCompanyRow = {
  ticker: string;
  horizons: Record<'6M' | '12M', { hits: number; direction_samples: number | null; hit_rate: number | null } | null>;
};

type Group = 'all' | 'mature' | 'partial' | 'pending';


const HORIZONS = ['6M', '12M'] as const;

function groupOf(row: TrackRecordCompanyRow): Exclude<Group, 'all'> {
  const mature = HORIZONS.filter((h) => row.horizons[h] !== null).length;
  return mature === 2 ? 'mature' : mature === 1 ? 'partial' : 'pending';
}

/**
 * Lista por empresa del track record: buscador, grupos por madurez con
 * conteos y paginación. Antes se pintaban las 855 filas seguidas, casi
 * todas «6M: N/D · 12M: N/D» mientras ningún horizonte había madurado:
 * la muestra pendiente se declara una vez por fila («Pendiente 6M · 12M»),
 * no como dos N/D, y solo se renderiza una página.
 */
export function TrackRecordCompanyList({ rows }: { rows: TrackRecordCompanyRow[] }) {
  const t = useT();
  const f = useFormat();
  const mode = useExperienceMode();
  // Misma pantalla, densidad progresiva: principiante lee de 10 en 10
  // con resumen llano; intermedio y experto, de 25 en 25.
  const pageSize = mode === 'principiante' ? 10 : 25;
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState<Group>('all');
  const [page, setPage] = useState(1);

  const counts = useMemo(() => {
    const byGroup = { mature: 0, partial: 0, pending: 0 };
    for (const row of rows) byGroup[groupOf(row)] += 1;
    return { all: rows.length, ...byGroup };
  }, [rows]);

  const filtered = useMemo(() => {
    const needle = query.trim().toUpperCase();
    const order = { mature: 0, partial: 1, pending: 2 } as const;
    return rows
      .filter((row) => (group === 'all' || groupOf(row) === group)
        && (!needle || row.ticker.includes(needle)))
      .sort((a, b) => order[groupOf(a)] - order[groupOf(b)] || a.ticker.localeCompare(b.ticker));
  }, [rows, query, group]);

  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pages);
  const visible = filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  const groupLabel = (value: Group) => t(`research.trackRecordPage.group_${value}`, { count: counts[value] });

  return (
    <section
      className="surface-card min-w-0 overflow-hidden rounded-xl border border-gray-700/60 bg-surface-1 p-5"
      data-testid="track-record-company-list"
    >
      <h2 className="text-sm font-semibold tracking-tight text-gray-100">
        {t('research.trackRecordPage.byCompany')}
      </h2>
      <p className="mt-1 text-xs leading-5 text-gray-400">
        {t('research.trackRecordPage.counts', {
          total: counts.all,
          mature: counts.mature,
          partial: counts.partial,
          pending: counts.pending,
        })}
      </p>

      <BeginnerNote className="mt-2 text-base leading-7 text-gray-300">
        {counts.mature + counts.partial === 0
          ? t('research.trackRecordPage.beginnerPending')
          : t('research.trackRecordPage.beginnerSummary')}
      </BeginnerNote>
      <BeginnerNote className="mt-1 text-base leading-7 text-gray-300">
        {t('research.trackRecordPage.beginnerNextStep')}
      </BeginnerNote>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          type="search"
          value={query}
          onChange={(event) => { setQuery(event.target.value); setPage(1); }}
          placeholder={t('research.trackRecordPage.searchPlaceholder')}
          aria-label={t('research.trackRecordPage.searchLabel')}
          className="min-h-12 min-w-36 flex-1 rounded-lg border border-gray-700/60 bg-surface-2/50 px-3 text-base text-gray-100 placeholder:text-gray-500 sm:max-w-64"
        />
        {(['all', 'mature', 'partial', 'pending'] as const).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={group === value}
            onClick={() => { setGroup(value); setPage(1); }}
            className={`inline-flex min-h-12 items-center rounded-lg border px-3 text-sm ${
              group === value
                ? 'border-teal-500/60 bg-teal-500/10 font-medium text-teal-200'
                : 'border-gray-700/60 text-gray-300 hover:border-teal-500/40 hover:text-teal-200'
            }`}
          >
            {groupLabel(value)}
          </button>
        ))}
      </div>

      {visible.length === 0 ? (
        <p className="mt-4 text-sm text-gray-400">{t('research.trackRecordPage.noMatches')}</p>
      ) : (
        <ul className="mt-3 divide-y divide-gray-700/40">
          {visible.map((row) => {
            const pending = HORIZONS.filter((h) => row.horizons[h] === null);
            return (
              <li key={row.ticker} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                <Link
                  className="inline-flex min-h-12 items-center font-mono font-semibold text-teal-300 transition-colors hover:text-teal-200"
                  data-track-anchor={`company:${row.ticker}`}
                  href={`/research/${encodeURIComponent(row.ticker)}`}
                >
                  {row.ticker}
                </Link>
                <span className="flex flex-wrap items-center gap-2 text-xs">
                  {HORIZONS.map((horizon) => {
                    const stats = row.horizons[horizon];
                    if (!stats) return null;
                    const rate = stats.hit_rate === null ? f.na : f.formatPercent(stats.hit_rate, { fromRatio: true, digits: 0 });
                    const ratio = stats.direction_samples !== null && stats.direction_samples > 0
                      ? ` (${stats.hits}/${stats.direction_samples})` : '';
                    return (
                      <span
                        key={horizon}
                        className={`rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 tabular-nums ${
                          stats.hit_rate !== null && stats.hit_rate >= 0.5 ? 'text-good' : 'text-gray-300'
                        }`}
                      >
                        {`${horizon}: ${rate}${ratio}`}
                      </span>
                    );
                  })}
                  {pending.length > 0 ? (
                    <span className="rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 text-gray-400">
                      {t('research.trackRecordPage.pendingHorizons', { horizons: pending.join(' · ') })}
                    </span>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {filtered.length > pageSize ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setPage(currentPage - 1)}
            className="inline-flex min-h-12 items-center rounded-lg border border-gray-700/60 px-3 text-sm text-gray-200 disabled:opacity-40"
          >
            {t('research.trackRecordPage.previous')}
          </button>
          <span className="text-xs tabular-nums text-gray-400">
            {t('research.trackRecordPage.pageInfo', { page: currentPage, pages, total: filtered.length })}
          </span>
          <button
            type="button"
            disabled={currentPage >= pages}
            onClick={() => setPage(currentPage + 1)}
            className="inline-flex min-h-12 items-center rounded-lg border border-gray-700/60 px-3 text-sm text-gray-200 disabled:opacity-40"
          >
            {t('research.trackRecordPage.next')}
          </button>
        </div>
      ) : null}

      <div className="mt-4">
        <AdvancedDetail title={t('research.trackRecordPage.detailTitle')}>
          <p className="text-sm leading-6 text-gray-400">
            {t('research.trackRecordPage.detailBody')}
          </p>
        </AdvancedDetail>
      </div>
    </section>
  );
}
