import Link from 'next/link';

import { Panel } from '@/components/ui/panel';
import { Stat } from '@/components/ui/stat';
import { getFormat, getT } from '@/lib/i18n/server';
import type { TranslationKey } from '@/lib/i18n/t';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';
import { dividendYieldReading } from '@/lib/research/canonical-dividend';
import { adrBasis, canonicalEpsTtm, canonicalPayout } from '@/lib/research/canonical-metrics';
import { sameTargetUnit } from '@/lib/analyst-target-currency';
import type { ResearchTtm } from '@/lib/research/ttm-display';
import { dividendJumpNotice } from '@/lib/research/dividends';

const FREQUENCY_KEYS: Record<number, TranslationKey> = {
  1: 'research.dividends.frequencyAnnual',
  2: 'research.dividends.frequencySemiannual',
  4: 'research.dividends.frequencyQuarterly',
  12: 'research.dividends.frequencyMonthly',
};

function frequencyText(dividends: CompanyDividends | null, ti: TranslateFn, na: string): { value: string; hint: string } {
  if (!dividends) {
    return { value: na, hint: ti('research.dividends.frequencyLoadError') };
  }
  if (dividends.frequency_basis === 'no_records') {
    return { value: na, hint: ti('research.dividends.frequencyNoRecords') };
  }
  if (dividends.frequency_basis === 'insufficient_coverage') {
    return { value: na, hint: ti('research.dividends.frequencyInsufficient') };
  }
  if (dividends.frequency_per_year == null) {
    return { value: na, hint: ti('research.dividends.frequencyNotInferred') };
  }
  const count = dividends.frequency_per_year;
  if (count === 0) {
    return { value: ti('research.dividends.frequencyNoPayments'), hint: ti('research.dividends.frequencyHint') };
  }
  return {
    value: FREQUENCY_KEYS[count] ? ti(FREQUENCY_KEYS[count]) : ti('research.dividends.frequencyPayments', { count }),
    hint: ti('research.dividends.frequencyHint'),
  };
}

function sourceText(source: string, ti: TranslateFn): string {
  if (source === 'yahoo_finance') return ti('research.dividends.sourceYahoo');
  if (source === 'fmp') return ti('research.dividends.sourceFmp');
  return source;
}

/**
 * Bloque de dividendos de la ficha: cifras de la cabecera (KeyStats) e
 * historial ya ingerido para esta empresa y tenant. Nunca rellena huecos:
 * un dato ausente se pinta N/D con su motivo y el historial vacio se declara
 * como "sin filas guardadas", no como "la empresa no paga".
 */
export async function DividendSnapshotPanel({
  keyStats,
  dividends,
  livePrice = null,
  liveCurrency,
  ttm = null,
}: {
  currency: string | null | undefined;
  keyStats: KeyStats | null;
  dividends: CompanyDividends | null;
  /**
   * Cotización de la cabecera (misma lectura que Vistazo). Con ella,
   * el yield es DPS / precio vivo, el mismo valor que en Vistazo
   * (auditoría 7, hallazgo e). Sin ella, la rentabilidad es N/D con
   * motivo: el ratio de Yahoo es otra definición de otra fecha (A11).
   */
  livePrice?: number | null;
  liveCurrency?: string | null;
  /** TTM canónico: su BPA alimenta el payout, el mismo que en Vistazo. */
  ttm?: ResearchTtm | null;
}) {
  const [ti, f] = await Promise.all([getT(), getFormat()]);
  const statCurrency = keyStats?.currency;
  const dividendRate = keyStats?.dividend_rate;
  // Una sola rentabilidad canónica (ronda A11): el derivado DPS / precio
  // vivo, sin fallback al ratio del proveedor (otra definición, de otra
  // fecha: 0,41 % frente a 0,80 % en NVDA según llegase la cotización).
  // Sin precio vivo la rentabilidad es N/D con motivo.
  const dividendYield = dividendYieldReading(keyStats, livePrice, liveCurrency, { providerFallback: false });
  // Payout canónico = DPS / BPA TTM canónico, el MISMO que pinta Vistazo
  // (canonicalPayout). Antes este panel pintaba el payout_ratio de Yahoo
  // bajo la misma etiqueta «Payout»: dos payouts distintos en la misma
  // ficha (A15, datos-coherencia), el mismo defecto que A7e corrigió en
  // Vistazo. Sin DPS o sin BPA TTM canónico en la misma divisa: N/D.
  const eps = canonicalEpsTtm(ttm);
  const payoutRatio = sameTargetUnit(keyStats?.currency, eps?.currency)
    ? canonicalPayout(dividendRate, eps?.value, adrBasis(keyStats))
    : null;
  const exDividend = keyStats?.ex_dividend ?? null;
  const frequency = frequencyText(dividends, ti, f.na);
  const missingAnnual = ti('research.dividends.noVerifiedDps');
  const missingMarket = ti('research.dividends.noMarketData');
  const lastFetched = dividends?.last_fetched_at
    ? ti('research.dividends.lastFetched', { date: f.formatMarketDate(dividends.last_fetched_at) })
    : null;

  return (
    <Panel
      className="min-w-0 scroll-mt-6"
      actions={
        <Link
          className="inline-flex min-h-11 items-center text-sm text-teal-300 hover:text-teal-200 sm:min-h-0"
          href="/calendar/dividendos"
          scroll={false}
        >
          {ti('research.dividends.calendarLink')}
        </Link>
      }
      description={ti('research.dividends.description')}
      id="dividendos"
      title={ti('research.dividends.title')}
    >
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <div>
          <Stat
            label={ti('research.dividends.yieldLabel')}
            size="sm"
            value={dividendYield ? f.formatPercent(dividendYield.value, { digits: 2 }) : f.na}
            hint={!dividendYield ? missingMarket : dividendYield.kind === 'provider' ? ti('research.dividends.sourceYahoo') : undefined}
          />
        </div>
        <div>
          <Stat
            label={ti('research.dividends.payoutLabel')}
            size="sm"
            value={payoutRatio != null ? f.formatPercent(payoutRatio, { digits: 1 }) : f.na}
            hint={payoutRatio == null ? missingMarket : undefined}
          />
        </div>
        <div>
          <Stat
            label={ti('research.dividends.annualLabel')}
            size="sm"
            value={dividendRate != null && statCurrency ? f.formatPrice(dividendRate, statCurrency) : f.na}
            hint={dividendRate != null && statCurrency ? ti('research.dividends.sourceYahoo') : missingAnnual}
          />
        </div>
        <div>
          <Stat
            label={exDividend?.upcoming ? ti('research.dividends.exDividendNext') : ti('research.dividends.exDividendLast')}
            size="sm"
            value={exDividend ? f.formatMarketDate(exDividend.date) : f.na}
            hint={exDividend ? ti('research.dividends.sourceYahoo') : ti('research.dividends.noExDate')}
          />
        </div>
        <div>
          <Stat
            label={ti('research.dividends.frequencyLabel')}
            size="sm"
            value={frequency.value}
            hint={frequency.hint}
          />
        </div>
      </div>

      <div className="mt-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold text-gray-200">{ti('research.dividends.historyTitle')}</h3>
          {dividends ? (
            <p className="text-xs text-gray-500">
              {ti('research.dividends.historyRange', {
                desde: f.formatMarketDate(dividends.desde),
                hasta: f.formatMarketDate(dividends.hasta),
              })}
            </p>
          ) : null}
        </div>

        {dividends === null ? (
          <p role="status" className="mt-3 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-sm text-amber-200">
            {ti('research.dividends.loadError')}
          </p>
        ) : dividends.count === 0 ? (
          <div className="mt-3 rounded-lg border border-gray-800 p-4 text-sm text-gray-400">
            <p className="font-medium text-gray-300">{f.na}</p>
            <p className="mt-1">{ti('research.dividends.emptyHistory')}</p>
          </div>
        ) : (
          <div className="mt-3 w-full min-w-0 max-w-full max-h-80 overflow-auto rounded-lg border border-gray-800" role="region" aria-label={ti('research.dividends.historyAria')} tabIndex={0}>
            <table className="w-full min-w-[520px] text-left text-sm">
              <thead className="sticky top-0 bg-surface-1">
                <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
                  <th className="px-3 py-2" scope="col">{ti('research.dividends.colDate')}</th>
                  <th className="px-3 py-2 text-right" scope="col">{ti('research.dividends.colAmount')}</th>
                  <th className="px-3 py-2" scope="col">{ti('research.dividends.colCurrency')}</th>
                  <th className="px-3 py-2" scope="col">{ti('research.dividends.colSource')}</th>
                </tr>
              </thead>
              <tbody>
                {dividends.records.map((record) => (
                  <tr className="border-b border-gray-900 last:border-0" key={`${record.ex_date}-${record.amount}-${record.currency}-${record.source}`}>
                    <th className="whitespace-nowrap px-3 py-2 text-left font-normal text-gray-200" scope="row">
                      {f.formatMarketDate(record.ex_date)}
                      {record.pay_date ? (
                        <span className="block text-xs text-gray-500">{ti('research.dividends.paidOn', { date: f.formatMarketDate(record.pay_date) })}</span>
                      ) : null}
                    </th>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">
                      {f.formatNumber(record.amount, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-gray-300">{record.currency}</td>
                    <td className="px-3 py-2 text-gray-400">{sourceText(record.source, ti)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {dividends?.uncertain.length ? (
          <p role="status" className="mt-3 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-xs text-amber-200">
            {ti('research.dividends.uncertain', {
              dates: dividends.uncertain.map((event) => f.formatMarketDate(event.ex_date)).join(', '),
            })}
          </p>
        ) : null}

        {(() => {
          // Salto brusco en el historial (ronda A11): un cambio de 2x o
          // más entre dos pagos consecutivos se declara con sus fechas e
          // importes; la tabla sola no lo dice (NVDA: 0,01 → 0,25 US$).
          const jump = dividends ? dividendJumpNotice(dividends.records) : null;
          if (!jump) return null;
          return (
            <p role="status" className="mt-3 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-xs text-amber-200">
              {ti('research.dividends.jumpNotice', {
                from: f.formatPrice(jump.from.amount, jump.from.currency),
                fromDate: f.formatMarketDate(jump.from.ex_date),
                to: f.formatPrice(jump.to.amount, jump.to.currency),
                toDate: f.formatMarketDate(jump.to.ex_date),
              })}
            </p>
          );
        })()}

        <p className="mt-3 text-xs leading-5 text-gray-500 [overflow-wrap:anywhere]">
          {ti('research.dividends.provenance')}
          {lastFetched ? ` ${lastFetched}.` : ''}
        </p>
      </div>
    </Panel>
  );
}

export { frequencyText, sourceText };
