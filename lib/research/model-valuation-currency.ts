// NumberFormat accepts any three-letter code, even if it is not a currency.
const MODEL_CURRENCIES = new Set(Intl.supportedValuesOf?.('currency') ?? []);
const NON_VALUATION_CURRENCIES = new Set(['XXX', 'XTS', 'XAG', 'XAU', 'XBA', 'XBB', 'XBC', 'XBD', 'XDR', 'XPD', 'XPT', 'XSU', 'XUA']);

export function isModelCurrency(value: unknown): value is string {
  return typeof value === 'string' && MODEL_CURRENCIES.has(value) && !NON_VALUATION_CURRENCIES.has(value);
}
