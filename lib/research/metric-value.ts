// @ts-expect-error explicit extension is needed by node strip-types tests.
import { formatProvenanceValue } from './provenance-format.ts';
// @ts-expect-error TS5097
import { RESEARCH_BPS_UNITS, RESEARCH_FRACTION_UNITS, RESEARCH_PERCENT_UNITS, researchMoneyUnit } from './monetary-unit.ts';
// @ts-expect-error TS5097
import { naFor } from '../format.ts';
// @ts-expect-error TS5097
import { createTranslator } from '../i18n/translate.ts';

/** Respect the fact's unit; never substitute the listing's currency or ADS basis. */
export function formatResearchMetric(
  value: number | string | null | undefined,
  unit: string,
  locale: 'es' | 'en' = 'es',
): string {
  const na = naFor(locale);
  if (value == null || value === '') return na;
  const parsed = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(parsed)) return na;
  const rawUnit = unit.trim();
  const money = researchMoneyUnit(rawUnit);
  // Inglés (Ajustes → Idioma): «$3.10/share»; español sin cambios («3,10 US$/acción»).
  const fixedMoney = (currency: string) => new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
    style: 'currency', currency, useGrouping: 'always', minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(parsed);
  if (money?.kind === 'major' && money.form === 'share' && rawUnit.includes('/')) {
    return createTranslator(locale)('research.metricPerShare', { amount: fixedMoney(money.code) });
  }
  if (money?.kind === 'major' && money.form === 'amount' && Math.abs(parsed) < 1e6) return fixedMoney(money.code);
  // Keep the provenance contract for scales and subunits. A monetary-shaped
  // but unverified token reaches its explicit neutral fallback there.
  const lower = rawUnit.toLowerCase();
  const known = money !== null
    || RESEARCH_FRACTION_UNITS.has(lower) || RESEARCH_PERCENT_UNITS.has(lower) || RESEARCH_BPS_UNITS.has(lower)
    || /^[$€£¥](?:k|m|bn|b)$/i.test(rawUnit)
    || /^(?:thousands|millions|billions)(?:OfShares|_shares|_acciones)$/i.test(rawUnit)
    || /^(?:shares|acciones)_(?:thousands|millions|billions)$/i.test(rawUnit)
    || ['shares', 'share', 'pure', 'unitless', 'dimensionless', 'x'].includes(lower);
  return formatProvenanceValue(parsed, known ? rawUnit : '', locale);
}
