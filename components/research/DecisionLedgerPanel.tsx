import Link from 'next/link';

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
  realized_return?: number | null;
  excess_return?: number | null;
  benchmark_status?: string;
};

function evaluationOf(entry: DecisionLedgerEntry, days: number): Evaluation | undefined {
  return (entry.evaluations as Evaluation[]).find((ev) => ev.horizon_days === days);
}

export async function DecisionLedgerPanel({ data }: { data: DecisionLedger | null }) {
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
        return kind;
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
        return t('research.decisionLedger.stance.positive');
      case 'negative':
        return t('research.decisionLedger.stance.negative');
      case 'neutral':
        return t('research.decisionLedger.stance.neutral');
      default:
        return stance;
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
        return bias;
    }
  };

  return (
    <section
      aria-labelledby="decision-ledger-title"
      className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5"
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
        <p role="status" className="mt-3 text-sm text-amber-200">
          {t('research.decisionLedger.unavailable')}
        </p>
      ) : data.entries_total === 0 ? (
        <p className="mt-3 text-sm text-gray-400">{t('research.decisionLedger.empty')}</p>
      ) : (
        <>
          <ul className="mt-3 flex flex-wrap gap-2 text-xs text-gray-300">
            {TYPES.map((kind) => (
              <li key={kind} className="rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 tabular-nums">
                {typeLabel(kind)}: {data.counts_by_type[kind] ?? 0}
              </li>
            ))}
            {HORIZONS.map((days) => {
              const samples = TYPES.reduce(
                (sum, kind) => sum + (data.summary[kind]?.[String(days)]?.samples ?? 0),
                0,
              );
              return (
                <li key={days} className="rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 tabular-nums">
                  {t('research.decisionLedger.matured', { days, samples })}
                </li>
              );
            })}
          </ul>
          {data.status === 'pending' && data.first_maturity_date ? (
            <p className="mt-3 text-sm text-gray-300">
              {t('research.decisionLedger.pending', {
                date: fmt.formatDate(data.first_maturity_date),
              })}
            </p>
          ) : null}
          <ul className="mt-2 divide-y divide-gray-700/40">
            {data.entries.map((entry) => (
              <li key={entry.id} className="py-2.5">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  <Link
                    className="inline-flex min-h-11 items-center font-mono font-semibold text-teal-300 transition-colors hover:text-teal-200"
                    href={`/research/${encodeURIComponent(entry.ticker)}`}
                  >
                    {entry.ticker}
                  </Link>
                  <span className="text-xs text-gray-400">
                    {fmt.formatDate(entry.decision_date)} · {typeLabel(entry.decision_type)}
                    {entry.source_status === 'draft' ? ` · ${t('research.decisionLedger.draft')}` : ''}
                  </span>
                  <span className="font-medium text-gray-100">{stanceLabel(entry.stance)}</span>
                  <span className="text-xs tabular-nums text-gray-400">
                    {t('research.decisionLedger.conviction', { value: pct(entry.conviction) })}
                  </span>
                  <span className="ml-auto flex flex-wrap gap-1.5 text-xs tabular-nums">
                    {HORIZONS.map((days) => {
                      const ev = evaluationOf(entry, days);
                      const matured = ev?.status === 'matured';
                      const value = matured
                        ? `${days}d: ${pct(ev?.excess_return, true)}`
                        : `${days}d: ${fmt.na}`;
                      return (
                        <span
                          key={days}
                          className="rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 text-gray-300"
                          title={matured ? t('research.decisionLedger.excessHint', { benchmark: entry.benchmark_ticker }) : undefined}
                        >
                          {value}
                        </span>
                      );
                    })}
                  </span>
                </div>
                <details>
                  <summary className="flex min-h-11 cursor-pointer items-center text-xs font-medium text-teal-300">
                    {t('research.decisionLedger.detail')}
                  </summary>
                  <div className="space-y-2 pb-2 text-sm leading-6 text-gray-300">
                    {entry.price_at_decision !== null ? (
                      <p className="tabular-nums">
                        {t('research.decisionLedger.price', {
                          price: fmt.formatNumber(entry.price_at_decision, { maximumFractionDigits: 2 }),
                          currency: entry.price_currency ?? '',
                          benchmark: entry.benchmark_ticker,
                          benchmarkPrice:
                            entry.benchmark_price_at_decision !== null
                              ? fmt.formatNumber(entry.benchmark_price_at_decision, { maximumFractionDigits: 2 })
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
                            const title = String(cite.title || cite.url || cite.source || '');
                            const url = typeof cite.url === 'string' && cite.url.startsWith('http') ? cite.url : null;
                            return (
                              <li key={`${title}-${index}`}>
                                {url ? (
                                  <a className="text-teal-300 underline-offset-2 hover:underline" href={url} rel="noreferrer" target="_blank">
                                    {title}
                                  </a>
                                ) : (
                                  title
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
        </>
      )}
    </section>
  );
}
