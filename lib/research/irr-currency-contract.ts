// Mirror the IRR endpoint's currency contract in data-engine/app/valuation/currency.py.
// Kept at this boundary for legacy payloads; Intl.NumberFormat only checks syntax.
const MAJOR_UNITS = new Set((
  'AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF '+
  'BMD BND BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF '+
  'CLP CNH CNY COP COU CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP ERN '+
  'ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG '+
  'HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW '+
  'KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP '+
  'MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB '+
  'PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK '+
  'SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP '+
  'TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV '+
  'WST XAF XAG XAU XBA XBB XBC XBD XCD XCG XDR XOF XPD XPF XPT XSU '+
  'XUA YER ZAR ZMW ZWG ZWL '
).trim().split(/\s+/));
const MINOR_UNITS = new Set(['GBX', 'GBP', 'GBPENCE', 'ZAC', 'ILA', 'ILX']);

/** Validate without rescaling or replacing the reported unit (GBp is not GBP). */
export function isIrrCurrencyUnit(value: string | null | undefined): value is string {
  const code = typeof value === 'string' ? value.trim().toUpperCase() : '';
  return MAJOR_UNITS.has(code) || MINOR_UNITS.has(code);
}
