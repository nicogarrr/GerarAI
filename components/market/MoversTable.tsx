import Link from 'next/link';

import type { MarketMover } from '@/lib/actions/market.actions';
import { changeToneClass, isValidCurrencyCode } from '@/lib/format';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { companyDisplayName } from '@/lib/company-display';
import { TickerContextBadges } from '@/components/common/TickerContextBadges';

export type TickerSets = { portfolioTickers: ReadonlySet<string>; watchlistTickers: ReadonlySet<string> };

export async function MoversTable({ rows, caption, tickerSets, showVolume = false }: { rows: MarketMover[]; caption: string; tickerSets: TickerSets; showVolume?: boolean }) {
  const t = await getT();
  const locale = await getLocale();
  // Cifras y fechas con el formato del idioma elegido (Ajustes → Idioma).
  const { formatCompact, formatMarketDate, formatNumber, formatPercent, formatPrice, formatUserDateTime, na: NA } = await getFormat();
  const formatPct = (value: number | null): string => {
    // `value == null` y no `!value`: un 0,00 % es un dato, no una ausencia.
    // Una caída < -100 % es imposible (error de unidad/escala): N/D.
    if (value == null || !Number.isFinite(value) || value < -100) return NA;
    // signDisplay: 'always' imprime el + en es-ES sin concatenarlo a mano
    return formatPercent(value, { fromRatio: false, digits: 2, signDisplay: 'always' });
  };
  if (!rows.length) {
    return <p className="text-sm text-gray-500">{t('movers.table.empty')}</p>;
  }
  return (
    /*
     * Misma <table> en el DOM en todos los viewports (accesibilidad y
     * tests): en <md las filas se muestran como cards apiladas
     * (display block + etiquetas por celda) y desde md como tabla.
     * Es el mismo patrón que la tabla principal de /screener: sin él,
     * subidas/bajadas/activas eran la única tabla densa del screener con
     * scroll horizontal en móvil (UX-10, auditoría 4 §2.7).
     */
    <div aria-label={caption} className="scroll-affordance-x overflow-x-auto [contain:layout_paint]" role="region" tabIndex={0}>
      <table className="w-full text-left text-xs sm:text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="hidden text-xs uppercase text-gray-500 md:table-header-group">
          <tr>
            <th className="border-b border-gray-800 py-2 pr-2" scope="col">{t('movers.table.company')}</th>
            <th className="border-b border-gray-800 px-2 py-2 text-right" scope="col">{t('movers.table.price')}</th>
            <th className="border-b border-gray-800 px-2 py-2 text-right" scope="col">{t('movers.table.change')}</th>
            {showVolume ? <th className="hidden border-b border-gray-800 py-2 pl-2 text-right md:table-cell" scope="col">{t('movers.table.volume')}</th> : null}
          </tr>
        </thead>
        <tbody className="block space-y-3 md:table-row-group md:space-y-0">
          {rows.map((row) => (
            <tr className="block rounded-xl border border-gray-700/60 bg-surface-2/50 p-4 max-md:[content-visibility:auto] max-md:[contain-intrinsic-size:auto_140px] md:table-row md:rounded-none md:border-0 md:border-b md:border-gray-900 md:bg-transparent md:p-0" key={row.ticker}>
              <th className="flex items-center justify-between gap-3 py-1 text-left text-sm font-normal md:table-cell md:py-3 md:pr-2" scope="row">
                {/* Etiqueta visual de la tarjeta: duplica la cabecera de columna,
                    que el lector de pantalla ya anuncia. Sin aria-hidden, el
                    nombre accesible de la fila empezaba por «Empresa» y los
                    tests que buscan la fila por ticker dejaban de encontrarla. */}
                <span aria-hidden="true" className="shrink-0 text-xs text-gray-500 md:hidden">{t('movers.table.company')}</span>
                <div className="min-w-0 text-right md:text-left">
                <Link className="relative font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']" href={`/research/${row.ticker}`}>
                  {row.ticker}
                </Link>
                {/* Nombre siempre: sin nombre declarado va N/D, no un hueco
                    con solo el ticker (auditoria 15-dic-2026). */}
                <div className="ml-auto wrap-anywhere text-sm text-gray-400 md:ml-0 md:max-w-56 md:truncate" title={companyDisplayName(row.name, row.ticker, locale)}>{companyDisplayName(row.name, row.ticker, locale)}</div>
                {showVolume ? <div className="mt-1 text-xs text-gray-500 md:hidden">{t('movers.table.volShort')} {row.volume == null || !Number.isFinite(row.volume) || row.volume < 0 ? NA : formatCompact(row.volume, { maximumFractionDigits: 1 })}</div> : null}
                <TickerContextBadges
                  portfolioTickers={tickerSets.portfolioTickers}
                  ticker={row.ticker}
                  watchlistTickers={tickerSets.watchlistTickers}
                />
                </div>
              </th>
              <td className="flex items-start justify-between gap-3 py-1 px-0 text-right text-gray-300 md:table-cell md:py-3 md:px-2">
                <span aria-hidden="true" className="shrink-0 text-xs text-gray-500 md:hidden">{t('movers.table.price')}</span>
                <div className="min-w-0 text-right">
                {/* Sin divisa valida el precio se muestra sin simbolo, nunca como USD inventado (regla de lib/format).
                    Sin precio (divisa no declarada) va N/D con su motivo. */}
                <span className="whitespace-nowrap">{row.price == null || !Number.isFinite(row.price) || row.price <= 0 ? NA : isValidCurrencyCode(row.currency) ? formatPrice(row.price, row.currency) : formatNumber(row.price)}</span>
                {row.price == null && row.price_note ? <div className="ml-auto max-w-[7.5rem] text-xs text-gray-500">{t('movers.table.currencyUndeclared')}</div> : null}
                {row.date ? (
                  <div className="ml-auto max-w-[7.5rem] text-xs text-gray-500 max-md:wrap-anywhere">
                    <span className="md:whitespace-nowrap">{t('movers.table.dateOf', { date: formatMarketDate(row.date) })}</span>
                    {row.registered_at ? <span className="block md:whitespace-nowrap">{t('movers.table.registered', { datetime: formatUserDateTime(row.registered_at, { hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }) })}</span> : null}
                  </div>
                ) : null}
                </div>
              </td>
              <td className={`flex items-center justify-between gap-3 py-1 px-0 text-right whitespace-nowrap font-medium md:table-cell md:py-3 md:px-2 ${changeToneClass(row.change_pct != null && Number.isFinite(row.change_pct) && row.change_pct >= -100 ? row.change_pct : null)}`}>
                <span aria-hidden="true" className="shrink-0 text-xs font-normal text-gray-500 md:hidden">{t('movers.table.change')}</span>
                <span>{formatPct(row.change_pct)}</span>
              </td>
              {showVolume ? <td className="hidden py-3 pl-2 text-right whitespace-nowrap text-gray-400 md:table-cell">{row.volume == null || !Number.isFinite(row.volume) || row.volume < 0 ? NA : formatCompact(row.volume, { maximumFractionDigits: 1 })}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
