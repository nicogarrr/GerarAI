import Link from 'next/link';

import { factSourceUrl } from '@/components/research/FactSource';
import { InfoTip } from '@/components/ui/info-tip';
import type { DecisionLedger, DecisionLedgerEntry } from '@/lib/actions/decision-ledger.actions';
import { getFormat, getT } from '@/lib/i18n/server';

/**
 * Libro de decisiones: «qué dijimos y qué pasó» a 30/90/365 días frente a
 * SPY. Una fila compacta por decisión (tesis, recomendación o experto) con
 * postura, convicción y exceso; tesis, disenso, invalidación y citas quedan
 * tras el desplegable de cada fila y los sesgos tras la viñeta (i).
 */

const TYPES = ['thesis', 'recommendation', 'expert'] as const;
const HORIZONS = [30, 90, 365] as const;

type Evaluation = {
  horizon_days?: number;
  status?: string;
  target_date?: string;
  realized_return?: number | null;
  excess_return?: number | null;
  benchmark_status?: string;
};

type PendingSample = {
  ticker: string;
  decision_type: string;
  decision_date: string;
  stance: string;
  registered?: boolean;
  horizons: { days: number; target_date: string; status?: string }[];
};

type HorizonCounts = { total: number; verified: number; pending: number; unverifiable: number };

/** Campos nuevos del libro; opcionales hasta regenerar el OpenAPI del frontend. */
export type DecisionLedgerData = DecisionLedger & {
  pending_total?: number;
  pending_sample?: PendingSample[];
  horizon_counts?: Record<string, HorizonCounts>;
};

function evaluationOf(entry: DecisionLedgerEntry, days: number): Evaluation | undefined {
  return (entry.evaluations as Evaluation[]).find((ev) => ev.horizon_days === days);
}

export async function DecisionLedgerPanel({ data }: { data: DecisionLedgerData | null }) {
  const t = await getT();
  const fmt = await getFormat();
  const pct = (value: number | null | undefined, sign = false) =>
    value === null || value === undefined
      ? fmt.na
      : fmt.formatPercent(value, { fromRatio: true, digits: 1, signDisplay: sign ? 'always' : 'auto' });
  const typeLabel = (kind: string) => {
    switch (kind) {
      case 'thesis':
        return t('research.decisionLedger.type.thesis');
      case 'recommendation':
        return t('research.decisionLedger.type.recommendation');
      case 'expert':
        return t('research.decisionLedger.type.expert');
      default:
        return t('research.decisionLedger.other');
    }
  };
  const stanceLabel = (stance: string) => {
    switch (stance) {
      case 'attractive':
        return t('research.decisionLedger.stance.attractive');
      case 'watch':
      case 'vigilar':
        return t('research.decisionLedger.stance.vigilar');
      case 'expensive':
        return t('research.decisionLedger.stance.expensive');
      case 'estudiar':
        return t('research.decisionLedger.stance.estudiar');
      case 'no_prioritaria':
        return t('research.decisionLedger.stance.no_prioritaria');
      case 'sin_base':
        return t('research.decisionLedger.stance.sin_base');
      case 'positive':
      case 'bullish':
      case 'buy':
      case 'accumulate':
        return t('research.decisionLedger.stance.positive');
      case 'negative':
      case 'bearish':
      case 'sell':
      case 'avoid':
      case 'reduce':
        return t('research.decisionLedger.stance.negative');
      case 'neutral':
      case 'hold':
        return t('research.decisionLedger.stance.neutral');
      default:
        return t('research.decisionLedger.other');
    }
  };
  const biasLabel = (bias: string) => {
    switch (bias) {
      case 'survivorship':
        return t('research.decisionLedger.bias.survivorship');
      case 'lookahead':
        return t('research.decisionLedger.bias.lookahead');
      case 'selection':
        return t('research.decisionLedger.bias.selection');
      case 'overlap':
        return t('research.decisionLedger.bias.overlap');
      case 'benchmark_currency':
        return t('research.decisionLedger.bias.benchmark_currency');
      default:
        return t('research.decisionLedger.other');
    }
  };

  const targetDate = (decisionDate: string, days: number) => {
    const base = new Date(`${decisionDate}T00:00:00Z`);
    if (Number.isNaN(base.getTime())) return decisionDate;
    base.setUTCDate(base.getUTCDate() + days);
    return base.toISOString().slice(0, 10);
  };
  const pendingSample: PendingSample[] =
    data?.pending_sample ??
    (data?.entries ?? [])
      .map((entry) => ({
        ticker: entry.ticker,
        decision_type: entry.decision_type,
        decision_date: entry.decision_date,
        stance: entry.stance,
        registered: true,
        // Pendiente solo si el horizonte está pendiente o aún sin crear: un
        // estado desconocido es no verificable (como en horizonCounts), no
        // «pendiente» para siempre en la muestra.
        horizons: HORIZONS.filter((days) => {
          const status = evaluationOf(entry, days)?.status;
          return !status || status === 'pending';
        }).map((days) => ({
          days,
          target_date: evaluationOf(entry, days)?.target_date ?? targetDate(entry.decision_date, days),
          status: 'pending',
        })),
      }))
      .filter((item) => item.horizons.length > 0);
  const pendingTotal = data?.pending_total ?? pendingSample.length;
  const horizonCounts = (days: number): HorizonCounts => {
    const fromApi = data?.horizon_counts?.[String(days)];
    if (fromApi) return fromApi;
    // Sin conteos del backend: total = verificadas + pendientes + no
    // verificables sobre lo mostrado; el denominador nunca es solo lo maduro.
    const counts: HorizonCounts = { total: 0, verified: 0, pending: 0, unverifiable: 0 };
    for (const entry of data?.entries ?? []) {
      counts.total += 1;
      const status = evaluationOf(entry, days)?.status;
      if (status === 'matured') counts.verified += 1;
      else if (status && status !== 'pending') counts.unverifiable += 1;
      else counts.pending += 1;
    }
    return counts;
  };
  const pendingSection = pendingSample.length > 0 ? (
    <div className="mt-3" data-testid="decision-ledger-pending-sample">
      <h3 className="text-xs font-semibold text-gray-200">
        {t('research.decisionLedger.pendingSampleTitle')}
      </h3>
      <p className="mt-1 text-xs leading-5 text-gray-400">
        {t('research.decisionLedger.pendingSampleBody', { count: pendingTotal })}
        {pendingTotal > pendingSample.length
          ? ` ${t('research.decisionLedger.pendingSampleShowing', { shown: pendingSample.length, total: pendingTotal })}`
          : ''}
      </p>
      <ul className="mt-2 divide-y divide-gray-700/40">
        {pendingSample.map((item, index) => (
          <li key={`${item.ticker}-${item.decision_date}-${index}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
            <Link
              className="inline-flex min-h-11 min-w-11 items-center font-mono font-semibold text-teal-300 transition-colors hover:text-teal-200"
              href={`/research/${encodeURIComponent(item.ticker)}`}
            >
              {item.ticker}
            </Link>
            <span className="text-xs tabular-nums text-gray-400">
              {fmt.formatDateNumeric(item.decision_date)} · {typeLabel(item.decision_type)} · {stanceLabel(item.stance)}
            </span>
            <span className="flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-gray-300">
              {item.horizons.map((horizon) => (
                <span key={horizon.days}>
                  {t('research.decisionLedger.horizonPending', {
                    days: horizon.days,
                    date: fmt.formatDateNumeric(horizon.target_date),
                  })}
                </span>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </div>
  ) : null;

  return (
    <section
      aria-labelledby="decision-ledger-title"
      className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-5 [overflow-wrap:anywhere]"
      data-testid="decision-ledger"
    >
      <div className="flex items-center gap-1">
        <h2 id="decision-ledger-title" className="text-sm font-semibold tracking-tight text-gray-100">
          {t('research.decisionLedger.title')}
        </h2>
        <InfoTip label={t('research.decisionLedger.title')}>
          <p>{t('research.decisionLedger.method')}</p>
          <p className="font-medium text-gray-100">{t('research.decisionLedger.biasesTitle')}</p>
          <ul className="list-disc space-y-1 pl-4">
            {(data?.biases ?? ['survivorship', 'lookahead', 'selection', 'overlap', 'benchmark_currency']).map((bias) => (
              <li key={bias}>{biasLabel(bias)}</li>
            ))}
          </ul>
        </InfoTip>
      </div>
      <p className="mt-1 text-xs leading-5 text-gray-400">
        {t('research.decisionLedger.description', { benchmark: data?.benchmark_ticker ?? 'SPY' })}
      </p>

      {!data ? (
        <p role="status" className="mt-3 text-sm text-gray-300">
          {t('research.decisionLedger.unavailable')}
        </p>
      ) : data.entries_total === 0 && pendingSample.length === 0 ? (
        <p className="mt-3 text-sm text-gray-400">{t('research.decisionLedger.empty')}</p>
      ) : data.entries_total === 0 ? (
        pendingSection
      ) : (
        <>
          <div className="mt-3 space-y-1 border-y border-gray-800 py-2 text-xs tabular-nums text-gray-300">
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {TYPES.map((kind) => (
                <li key={kind}>{typeLabel(kind)}: {data.counts_by_type[kind] ?? 0}</li>
              ))}
            </ul>
            <ul className="flex flex-wrap gap-x-3 gap-y-1 text-gray-400">
              {HORIZONS.map((days) => {
                const counts = horizonCounts(days);
                return (
                  <li key={days}>
                    {/* Partición completa: verificadas + pendientes + no
                        verificables = total. Sin las no verificables
                        faltaban 13 de 780 sin explicación. */}
                    {t('research.decisionLedger.verifiedCounts', {
                      days,
                      verified: counts.verified,
                      total: counts.total,
                      pending: counts.pending,
                      unverifiable: counts.unverifiable,
                    })}
                  </li>
                );
              })}
            </ul>
          </div>
          {data.status === 'pending' && data.first_maturity_date ? (
            <p className="mt-3 text-sm text-gray-300">
              {t('research.decisionLedger.pending', {
                date: fmt.formatDateNumeric(data.first_maturity_date),
              })}
            </p>
          ) : null}
          <ul className="mt-2 divide-y divide-gray-700/40">
            {data.entries.map((entry) => (
              <li key={entry.id} className="py-2.5">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  <span className="flex w-full items-center gap-x-3 sm:w-auto">
                    <Link
                      className="inline-flex min-h-11 min-w-11 items-center font-mono font-semibold text-teal-300 transition-colors hover:text-teal-200"
                      data-track-anchor={`decision:${entry.id}`}
                      href={`/research/${encodeURIComponent(entry.ticker)}`}
                    >
                      {entry.ticker}
                    </Link>
                    <span className="text-xs text-gray-400">
                      {fmt.formatDateNumeric(entry.decision_date)} · {typeLabel(entry.decision_type)}
                      {entry.source_status === 'draft' ? ` · ${t('research.decisionLedger.draft')}` : ''}
                    </span>
                  </span>
                  <span className="font-medium text-gray-100">{stanceLabel(entry.stance)}</span>
                  {entry.conviction != null ? (
                    <span className="text-xs tabular-nums text-gray-400">
                      {t('research.decisionLedger.conviction', { value: pct(entry.conviction) })}
                    </span>
                  ) : null}
                  <span className="flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums md:ml-auto">
                    <span className="basis-full text-gray-400 md:basis-auto">
                      {t('research.decisionLedger.excessHint', { benchmark: entry.benchmark_ticker })}
                    </span>
                    {HORIZONS.map((days) => {
                      const ev = evaluationOf(entry, days);
                      const matured = ev?.status === 'matured';
                      const value = matured
                        ? `${days} d: ${pct(ev?.excess_return, true)}`
                        : ev?.status && ev.status !== 'pending'
                          ? t('research.decisionLedger.horizonUnverifiable', { days })
                          : t('research.decisionLedger.horizonPending', {
                              days,
                              date: fmt.formatDateNumeric(ev?.target_date ?? targetDate(entry.decision_date, days)),
                            });
                      return (
                        <span key={days} className="text-gray-200">
                          {value}
                        </span>
                      );
                    })}
                  </span>
                </div>
                <details>
                  <summary className="min-h-11 cursor-pointer py-3 text-xs font-medium text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-300">
                    {t('research.decisionLedger.detail')}
                    <span className="sr-only">: {entry.ticker}, {fmt.formatDateNumeric(entry.decision_date)}, {typeLabel(entry.decision_type)}</span>
                  </summary>
                  <div className="space-y-2 pb-2 text-sm leading-6 text-gray-300">
                    {entry.price_at_decision != null ? (
                      <p className="tabular-nums">
                        {t('research.decisionLedger.price', {
                          price: entry.price_currency
                            ? fmt.formatMoney(entry.price_at_decision, entry.price_currency)
                            : fmt.formatNumber(entry.price_at_decision, { maximumFractionDigits: 2 }),
                          benchmark: entry.benchmark_ticker,
                          benchmarkPrice:
                            entry.benchmark_price_at_decision != null
                              ? fmt.formatMoney(entry.benchmark_price_at_decision, 'USD')
                              : fmt.na,
                        })}
                      </p>
                    ) : null}
                    {entry.thesis_summary ? <p>{entry.thesis_summary}</p> : null}
                    {entry.dissent ? (
                      <p>
                        <span className="font-medium text-gray-100">{t('research.decisionLedger.dissent')}: </span>
                        {entry.dissent}
                      </p>
                    ) : null}
                    {entry.invalidation.length > 0 ? (
                      <div>
                        <p className="font-medium text-gray-100">{t('research.decisionLedger.invalidation')}</p>
                        <ul className="list-disc pl-5">
                          {entry.invalidation.map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {entry.citations.length > 0 ? (
                      <div>
                        <p className="font-medium text-gray-100">{t('research.decisionLedger.citations')}</p>
                        <ul className="list-disc pl-5">
                          {entry.citations.map((cite, index) => {
                            const rawUrl = typeof cite.url === 'string' ? cite.url.trim() : '';
                            const url = factSourceUrl(rawUrl);
                            const title = typeof cite.title === 'string' ? cite.title.trim() : '';
                            const source = typeof cite.source === 'string' ? cite.source.trim() : '';
                            // Las citas sin título pueden traer una URL de cientos de caracteres.
                            // Conservar el destino completo, no usarlo como etiqueta de la ficha.
                            const label = (title && title !== rawUrl ? title : source) || (url && new URL(url).hostname);
                            if (!label) return null;
                            return (
                              <li key={`${label}-${index}`}>
                                {url ? (
                                  <a
                                    className="inline-flex min-h-11 min-w-11 max-w-full items-center text-teal-300 underline underline-offset-2 hover:text-teal-200"
                                    href={url}
                                    aria-label={`${label}, ${entry.ticker}, ${fmt.formatDateNumeric(entry.decision_date)}, ${t('research.decisionLedger.citations')} ${index + 1}`}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                  >
                                    {label}
                                  </a>
                                ) : (
                                  label
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    ) : null}
                    <ul className="text-xs tabular-nums text-gray-400">
                      {HORIZONS.map((days) => {
                        const ev = evaluationOf(entry, days);
                        if (ev?.status !== 'matured') return null;
                        return (
                          <li key={days}>
                            {t('research.decisionLedger.outcome', {
                              days,
                              realized: pct(ev.realized_return, true),
                              excess: pct(ev.excess_return, true),
                              benchmark: entry.benchmark_ticker,
                            })}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                </details>
              </li>
            ))}
          </ul>
          {pendingSection}
        </>
      )}
    </section>
  );
}
