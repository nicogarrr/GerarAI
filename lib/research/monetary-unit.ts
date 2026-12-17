import nonmonetaryUnitAliases from './nonmonetary-unit-aliases.json' with { type: 'json' };

/** Display contract for declared Research units, not authorization to convert/trade. */
// Mirror of ISO_4217_CODES in data-engine/app/valuation/currency.py (see parity test).
// Includes historical codes the backend can still emit and CNH. Intl/ICU only
// localizes an already accepted code; it neither validates it nor defines the list.
const MAJOR_CURRENCIES = new Set(`
  AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN
  BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP
  ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR
  ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD
  MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR
  PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL
  THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF
  XAG XAU XBA XBB XBC XBD XCD XCG XDR XOF XPD XPF XPT XSU XUA YER ZAR ZMW ZWG ZWL CNH
`.trim().split(/\s+/));

// Read exact aliases before uppercasing: GBp (pence) is not GBP (pounds).
// USX is Yahoo's provider metadata for the USC instruments in Mercados;
// it is not a general-purpose Research unit.
const SUBUNIT_LABELS = new Map([
  ['GBp', 'p'], ['GBX', 'p'], ['GBPENCE', 'p'],
  ['ZAc', 'ZAC'], ['ZAC', 'ZAC'],
  ['ILA', 'ILA'], ['ILa', 'ILA'], ['ILX', 'ILX'],
  ['USC', '¢'],
]);

// Source tokens, not translated display strings. Classify the explicit rate
// aliases (including those from data-engine/app/core/units.py) before currency.
export const RESEARCH_FRACTION_UNITS: ReadonlySet<string> = new Set(nonmonetaryUnitAliases.fraction);
export const RESEARCH_PERCENT_UNITS: ReadonlySet<string> = new Set(nonmonetaryUnitAliases.percent);
export const RESEARCH_BPS_UNITS: ReadonlySet<string> = new Set(nonmonetaryUnitAliases.basisPoints);
const OTHER_NON_MONETARY: ReadonlySet<string> = new Set([
  'share', 'shares', 'count', 'number', 'units', 'unit', 'pure', 'unitless', 'dimensionless', 'x', 'times',
]);

function isNonMonetaryUnit(raw: string): boolean {
  const lower = raw.toLowerCase();
  return RESEARCH_FRACTION_UNITS.has(lower) || RESEARCH_PERCENT_UNITS.has(lower)
    || RESEARCH_BPS_UNITS.has(lower) || OTHER_NON_MONETARY.has(lower);
}

export type MoneyForm = 'amount' | 'share' | 'unit' | 'thousands' | 'millions' | 'billions';
export type ResearchMoneyUnit = {
  form: MoneyForm;
  code: string;
  kind: 'major' | 'subunit' | 'unverified';
  label?: string;
};

/** Null means not a monetary-shaped token. Unknown codes do not lend a scale or unit. */
export function researchMoneyUnit(unit: string): ResearchMoneyUnit | null {
  const rawUnit = unit.trim();
  if (isNonMonetaryUnit(rawUnit)) return null;
  const match = /^([a-z]{3}|gbpence)(?:\/shares?|_(per_share|per_unit|thousands|millions|billions))?$/i.exec(rawUnit);
  if (!match) return null;
  const raw = match[1];
  const code = raw.toUpperCase();
  const suffix = match[2]?.toLowerCase();
  const form: MoneyForm = suffix === 'per_share' || match[0].includes('/') ? 'share'
    : suffix === 'per_unit' ? 'unit'
      : suffix === 'thousands' || suffix === 'millions' || suffix === 'billions' ? suffix : 'amount';
  const label = SUBUNIT_LABELS.get(raw) ?? SUBUNIT_LABELS.get(code);
  if (label) return { form, code, kind: 'subunit', label };
  return { form, code, kind: MAJOR_CURRENCIES.has(code) ? 'major' : 'unverified' };
}

/** True only for a monetary-shaped token not accepted by the display contract. */
export function hasUnverifiedResearchMoneyUnit(unit: string | null | undefined): boolean {
  return researchMoneyUnit(unit ?? '')?.kind === 'unverified';
}
