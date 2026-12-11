import { createFormatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import type { DcfSensitivityView } from '@/lib/research/valuation-display';

/**
 * Tabla de sensibilidad del DCF (WACC × crecimiento de ingresos) junto al
 * DCF: el motor ya calcula el grid y la ficha no lo pintaba (auditoría A12
 * en vivo, 11-dic-2026: DCF sin tabla de sensibilidad, sin FCF base y sin
 * crecimiento terminal). La celda central es el caso base. Sin grid
 * válido, el componente no pinta nada (el llamador no lo monta).
 */
export function DcfSensitivityTable({ view, currency, locale }: {
  view: DcfSensitivityView;
  currency: string | null;
  locale: Locale;
}) {
  const t = createTranslator(locale);
  const fmt = createFormatters(locale);
  const money = (value: number) => currency ? fmt.formatMoney(value, currency) : fmt.formatNumber(value, { maximumFractionDigits: 2 });
  const pct = (value: number) => fmt.formatPercent(value, { fromRatio: true, digits: 1 });
  return (
    <div className="rounded-lg border border-gray-800 bg-surface-1 p-3" data-testid="dcf-sensitivity">
      <p className="text-xs font-semibold uppercase tracking-wider text-gray-300">{t('research.ficha.dcfSensitivityTitle')}</p>
      <p className="mt-1 text-xs leading-5 text-gray-400">{t('research.ficha.dcfSensitivityCaption')}</p>
      <div className="mt-3 overflow-x-auto" role="region" aria-label={t('research.ficha.dcfSensitivityTitle')} tabIndex={0}>
        <table className="w-full min-w-[420px] text-left text-sm">
          <thead>
            <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
              <th scope="col" className="py-2 pr-3">{t('research.ficha.dcfSensitivityGrowthHeader')}</th>
              {view.waccs.map((wacc) => (
                <th scope="col" className="whitespace-nowrap px-3 py-2 text-right" key={wacc}>{t('research.ficha.dcfSensitivityWaccHeader', { value: pct(wacc) })}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr className="border-b border-gray-900" key={row.growth}>
                <th scope="row" className="whitespace-nowrap py-2 pr-3 text-left font-normal tabular-nums text-gray-300">{pct(row.growth)}</th>
                {row.cells.map((cell, i) => (
                  <td
                    className={`whitespace-nowrap px-3 py-2 text-right tabular-nums ${cell.base ? 'bg-teal-400/10 font-semibold text-teal-200' : 'text-gray-300'}`}
                    key={view.waccs[i]}
                  >
                    {cell.value === null ? fmt.na : money(cell.value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
