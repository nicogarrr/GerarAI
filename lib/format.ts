/**
 * Helpers únicos de formateo para toda la app (es-ES).
 *
 * Toda cifra, fecha o importe visible en UI debe pasar por aquí: evita la
 * mezcla de formatos en-US/es-ES detectada en la auditoría de frontend y
 * garantiza separadores de miles/meses españoles en todos los viewports.
 */

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { DEFAULT_LOCALE, intlLocale, type Locale } from './i18n/locale.ts';

/**
 * Locale Intl por defecto (el del idioma por defecto de la app, es).
 * LEGACY: código nuevo recibe el locale como parámetro final opcional o usa
 * createFormatters()/useFormat()/getFormat(), que ligan cada función al
 * locale activo.
 */
export const FORMAT_LOCALE = 'es-ES';

/** Zona del mercado de referencia: cierres, velas y datos de cotizaciones. */
export const MARKET_TZ = 'America/New_York';

/** Zona del usuario: todo lo que es "su" fecha (suscripción, tenencias, CFD). */
export const USER_TZ = 'Europe/Madrid';

/** Valor numérico tolerante (string de backend, null, undefined) */
export type NumericInput = number | string | null | undefined;

/** Placeholder unificado para valores ausentes */
export const NA = 'N/D';

/**
 * Placeholder unificado para ESTADOS DE FLUJO: la tesis aún no se ha
 * generado, el job está en cola, la promesa no se ha conciliado.
 *
 * Por qué NO reutilizamos `NA` aunque los dos mean "no hay valor": `NA` dice
 * que el dato NO EXISTE o no se pudo traer y siempre arrastra un CTA de
 * reintento; `NO_CORRIDO` dice que el dato AÚN NO SE HA CALCULADO y no
 * lleva acción posible. Un token común impediría al usuario —y a soporte—
 * distinguir "GerarAI está roto" de "todavía no lo has pedido".
 */
export const NO_CORRIDO = 'No corrido';

/** Placeholder de valor ausente por idioma. */
const PLACEHOLDER_NA: Record<Locale, string> = { es: NA, en: 'N/A' };

/** Placeholder de flujo no corrido por idioma. */
const PLACEHOLDER_NOT_RUN: Record<Locale, string> = { es: NO_CORRIDO, en: 'Not run' };

/** NA del locale («N/D» es, «N/A» en). */
export function naFor(locale: Locale = DEFAULT_LOCALE): string {
  return PLACEHOLDER_NA[locale];
}

/** NO_CORRIDO del locale («No corrido» es, «Not run» en). */
export function noCorridoFor(locale: Locale = DEFAULT_LOCALE): string {
  return PLACEHOLDER_NOT_RUN[locale];
}


function toFinite(value: NumericInput): number | null {
  // Una cadena en blanco es ausencia, no cero: Number(' ') === 0 pintaba
  // «0,00 €» para un importe que el backend no trajo.
  if (value === null || value === undefined || (typeof value === 'string' && value.trim() === '')) return null;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

// Parser de números del usuario: UNA sola implementación, la de
// lib/i18n/parse-number.ts (antes había otra aquí con la gramática es
// idéntica pero la en más laxa: aceptaba «1.567» como decimal cuando puede
// ser miles es-ES — un factor 1000 silencioso en dinero, contra la regla de
// honestidad del propio módulo). Se reexporta para no romper importadores.
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { parseLocalizedNumber, parseLocalizedNumberDetailed, type LocalizedNumberError } from './i18n/parse-number.ts';
export { parseLocalizedNumber, parseLocalizedNumberDetailed };
export type { LocalizedNumberError };

/**
 * Precarga de inputs numéricos: el number del backend (p.ej. 6.0572 o 1e-7)
 * se escribe con la gramática es-ES del formulario («6,0572», «0,0000001»),
 * nunca con Number.toString() («6.0572», «1e-7»), que el propio parser del
 * formulario rechazaría o mostraría con punto decimal en una UI en español.
 * Sin separador de miles para no estorbar al editar; hasta 12 decimales para
 * que el valor sobreviva al round-trip guardar-sin-tocar. No finito -> ''.
 */
export function formatNumberForInput(value: number, locale: Locale = DEFAULT_LOCALE): string {
  if (!Number.isFinite(value)) return '';
  const text = new Intl.NumberFormat(intlLocale(locale), {
    useGrouping: false,
    maximumFractionDigits: 12,
  }).format(value);
  // Justo 3 decimales («1,234» en es, «1.234» en en) es lo que el parser
  // rechaza por ambiguo (¿decimal o miles?): editar una operación de 1,234
  // acciones o un precio de 12,345 daba «formato ambiguo» sin tocar nada.
  // Un 0 final lo deja inequívoco y con el mismo valor.
  return /^-?[1-9]\d*[.,]\d{3}$/.test(text) ? `${text}0` : text;
}

/**
 * ¿Es un día real del calendario? `new Date(2026, 1, 31)` rueda en silencio
 * al 3 de marzo: una fecha imposible del backend se pintaba como otra fecha
 * válida en vez de N/D. Se comprueba que los componentes sobreviven al viaje.
 */
function isRealCalendarDay(year: number, month: number, day: number): boolean {
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const probe = new Date(Date.UTC(year, month - 1, day));
  return probe.getUTCFullYear() === year && probe.getUTCMonth() === month - 1 && probe.getUTCDate() === day;
}

/** Literal UTC de un `YYYY-MM-DD` real; null si la forma no es esa o el día no existe. */
function dateOnlyLiteral(value: unknown): Date | null {
  const match = typeof value === 'string' ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(value) : null;
  if (!match) return null;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  return isRealCalendarDay(year, month, day) ? new Date(Date.UTC(year, month - 1, day)) : null;
}

/** ¿Una cadena es una fecha de calendario real YYYY-MM-DD? Rechaza
 *  «2026-13-99» o texto cualquiera: validación explícita para máximos y
 *  ordenaciones de fechas declaradas por un backend (RM-16). */
export function isValidDateOnly(value: unknown): value is string {
  return dateOnlyLiteral(value) !== null;
}

function toDate(value: string | number | Date | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  // "YYYY-MM-DD" es UTC midnight para `new Date(string)`: en un TZ negativo se
  // ve el día anterior. Se parsea como fecha local explícita (día del ledger,
  // fecha de transacción, vencimiento de CFD: son días de calendario, no
  // instantes). Cualquier otra cadena (ISO con hora, etc.) sí es un instante.
  const dateOnly = typeof value === 'string' ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(value) : null;
  if (dateOnly && !isRealCalendarDay(Number(dateOnly[1]), Number(dateOnly[2]), Number(dateOnly[3]))) return null;
  const date = dateOnly
    ? new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3]))
    : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * Número con separadores españoles (1.234,56).
 * Acepta `Intl.NumberFormatOptions` para decimales/notación.
 */
export function formatNumber(
  value: NumericInput,
  options: Intl.NumberFormatOptions = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  return new Intl.NumberFormat(intlLocale(locale), {
    maximumFractionDigits: 2,
    useGrouping: 'always',
    // Una cifra que redondea a cero es cero, sin signo: -0,0004 salía «-0»
    // (y formatCompact, que delega aquí, también). formatPercent ya lo hace.
    signDisplay: 'negative',
    ...options,
  }).format(parsed);
}

/** Display a numeric record cell without rounding a finite nonzero value to zero. */
export function formatRecordCellNumber(value: number, locale: Locale = DEFAULT_LOCALE): string {
  const magnitude = Math.abs(value);
  const options: Intl.NumberFormatOptions = magnitude !== 0 && magnitude < 0.0001
    ? { maximumSignificantDigits: 4, notation: magnitude < 1e-12 ? 'scientific' : 'standard' }
    : { maximumFractionDigits: 4 };
  return formatNumber(value, options, '—', locale);
}

// Case-sensitive display units. GBP and GBp must never collapse into one.
const RECORD_CELL_UNIT = String.raw`(?:GBP|GBp|GBX|USD|EUR|CHF|JPY|CAD|AUD|ZAR|ZAc|ILS|ILa|ILA|ILX|USC|US\$|[$€£¢%])`;
const RECORD_CELL_NUMBER = new RegExp(String.raw`^(\s*)(?:(${RECORD_CELL_UNIT})([ \t]*))?([+-]?(?:\d{1,3}(?:[.,]\d{3})+[.,]\d+|\d+(?:[.,]\d+)?))(?:[eE]([+-]?\d+))?(?:([ \t]*)(${RECORD_CELL_UNIT}))?(\s*)$`);

/** Numeric cells only. Free text, URLs and identifiers are not presentation numbers. */
export function formatRecordCellText(text: string, locale: Locale = DEFAULT_LOCALE): string {
  const match = RECORD_CELL_NUMBER.exec(text);
  if (!match) return text;
  const [, leading, prefix, prefixGap, mantissa, exponent, suffixGap, suffix, trailing] = match;
  if (prefix && suffix) return text;
  if (exponent === undefined) {
    // Do not normalize a rendered small magnitude a second time or apply the
    // general currency normalizer to a case-sensitive subunit.
    const declaredUnit = prefix ?? suffix;
    const alreadySpanish = /^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,4})?$/.test(mantissa);
    const alreadyTiny = /^[+-]?0[.,]0{3}\d/.test(mantissa);
    if (locale === 'en' || alreadySpanish || alreadyTiny || (declaredUnit && /^(?:GBp|GBX|ZAc|ILa|ILA|ILX|USC|¢)$/.test(declaredUnit))) return text;
    return normalizeVisibleFormat(text, locale);
  }
  if (!/[.,]/.test(mantissa) && !exponent.startsWith('-')) return text;
  if (/[.,].*[.,]/.test(mantissa)) return text;
  const value = Number(`${mantissa.replace(',', '.')}e${exponent}`);
  if (!Number.isFinite(value) || (value === 0 && /[1-9]/.test(mantissa))) return text;
  const formatted = formatRecordCellNumber(value, locale);
  const explicitPlus = mantissa.startsWith('+') && value > 0 ? '+' : '';
  return `${leading}${prefix ?? ''}${prefixGap ?? ''}${explicitPlus}${formatted}${suffixGap ?? ''}${suffix ?? ''}${trailing}`;
}

/** Compact label for a stored numeric alert threshold, not for user input.
 * `≈` means the label is rounded; the evaluator uses the original number. */
export function formatAlertThreshold(
  value: unknown,
  locale: Locale = DEFAULT_LOCALE,
  useGrouping?: Intl.NumberFormatOptions['useGrouping'],
): string | null {
  const raw = typeof value === 'string' ? value.trim() : typeof value === 'number' ? String(value) : '';
  const parsed = /^([+-]?)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(raw);
  if (!parsed || !(parsed[2] || parsed[3])) return null;
  const [, sign, whole, fraction = '', exponent = '0'] = parsed;
  const allDigits = whole + fraction;
  const first = allDigits.search(/[1-9]/);
  if (first < 0) return '0';
  // Number only checks magnitude bounds of the accepted input, never its precision.
  const bounds = Number(raw);
  if (!Number.isFinite(bounds) || bounds === 0) return null;
  const digits = allDigits.slice(first).replace(/0+$/, '');
  const decimalAt = whole.length + Number(exponent) - first;
  const decimalMark = locale === 'en' ? '.' : ',';
  const negative = sign === '-' ? '-' : '';
  if (decimalAt < -3) {
    // A decimal-place limit could conceal a real, nonzero threshold.
    return `${negative}${digits[0]}${digits.length > 1 ? decimalMark + digits.slice(1) : ''}E${decimalAt - 1}`;
  }
  const places = decimalAt >= 3 ? 2 : decimalAt >= 2 ? 3 : 4;
  const cut = decimalAt + places;
  const discarded = digits.slice(cut);
  const roundUp = discarded.length > 0 && discarded[0] >= '5';
  const rounded = (BigInt(digits.slice(0, cut).padEnd(cut, '0')) + BigInt(Number(roundUp)))
    .toString().padStart(places + 1, '0');
  const grouped = new Intl.NumberFormat(intlLocale(locale), { useGrouping }).format(BigInt(rounded.slice(0, -places)));
  const decimals = rounded.slice(-places).replace(/0+$/, '');
  return `${discarded ? '≈' : ''}${negative}${grouped}${decimals ? decimalMark + decimals : ''}`;
}

/**
 * Código de divisa aceptado por Intl (ISO 4217). Una divisa ausente o rara
 * NUNCA se sustituye por USD: el dato que la necesita se omite.
 */
export function isValidCurrencyCode(currency: string | null | undefined): currency is string {
    if (!currency) return false;
    // Peniques/centavos de Yahoo (GBp, GBX, GBx...) son unidades válidas de
    // cotización aunque no sean códigos ISO de tres letras: formatMoney ya las
    // pinta con su símbolo correcto. Rechazarlas hacía N/D en Movimientos y en
    // la ficha de valores de Londres.
    if (PENCE_CODES.has(currency.trim())) return true;
    if (!/^[A-Z]{3}$/.test(currency)) return false;
    try {
        new Intl.NumberFormat(FORMAT_LOCALE, { style: 'currency', currency });
        return true;
    } catch {
        return false;
    }
}

/**
 * Confianza de un dato como porcentaje (0.9 -> «90%»), con la regla del repo:
 * sin dato o no finito es N/D, nunca un «0%» inventado. `Number(null) * 100`
 * da 0 y `Number(undefined) * 100` da NaN; pintarlos como confianza medida
 * engaña (hoy el esquema no deja nulos, mañana puede dejarlos).
 */
export function formatConfidence(value: NumericInput, fallback: string = NA, locale: Locale = DEFAULT_LOCALE): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback;
  const pct = formatNumber(Math.round(parsed * 100), { maximumFractionDigits: 0 }, fallback, locale);
  // es-ES: espacio antes de % como formatPercent («90 %»); en: «90%».
  return locale === 'en' ? `${pct}%` : `${pct} %`;
}

/**
 * Peniques (Yahoo «GBp», «GBX»): Intl no distingue mayúsculas en el código de
 * divisa y pintaba 118,25 GBp como «118,25 GBP» (libras: x100). Se formatea
 * con las reglas de GBP y se sustituye el símbolo por «p»: el importe se
 * muestra en peniques, nunca se convierte en silencio.
 */
const PENCE_CODES = new Set(['GBp', 'GBX', 'GBx', 'GBPENCE']);

function isPence(currency: string | null | undefined): boolean {
  return typeof currency === 'string' && PENCE_CODES.has(currency.trim());
}

/** Espacio normal en vez del NBSP/NNBSP de Intl: en tarjeta y en texto
 * extraído se leía pegado («44,85GBP», «15,0%»); el importe no cambia. */
export function visibleIntlSpaces(text: string): string {
  return text.replace(/\u00a0|\u202f/g, ' ');
}

function formatCurrencyParts(value: number, currency: string, options: Intl.NumberFormatOptions, locale: Locale = DEFAULT_LOCALE): string {
  // Un importe que redondea a cero es cero, sin signo (-0,004 € salía «-0,00 €»),
  // como en formatNumber; quien pida otro signDisplay lo conserva.
  options = { signDisplay: 'negative', ...options };
  if (!isPence(currency)) {
    // Legacy rows can have an empty or malformed code. Keep the page usable.
    if (!/^[a-z]{3}$/i.test(currency.trim())) {
      return new Intl.NumberFormat(intlLocale(locale), {
        minimumFractionDigits: 2, ...options, style: 'decimal',
      }).format(value);
    }
    currency = currency.trim();
    // Espacio normal importe-divisa: el NBSP de Intl se leía pegado en la
    // tarjeta («44,85GBP», auditoría 14-dic); el importe no cambia.
    return visibleIntlSpaces(new Intl.NumberFormat(intlLocale(locale), { ...options, style: 'currency', currency })
      .format(value));
  }
  return visibleIntlSpaces(new Intl.NumberFormat(intlLocale(locale), { ...options, style: 'currency', currency: 'GBP' })
    .formatToParts(value)
    .map((part) => (part.type === 'currency' ? 'p' : part.value))
    .join(''));
}

const MONEY_MAX_FRACTION_DIGITS = 2;
const moneyPrecisionFormatter = new Intl.NumberFormat('en-US', {
  useGrouping: false, maximumFractionDigits: MONEY_MAX_FRACTION_DIGITS,
});

/** Numeric value at the default precision shown by formatMoney. */
export function roundForMoneyDisplay(value: number): number {
  return Number(moneyPrecisionFormatter.format(value));
}

/**
 * Importe monetario en es-ES para TODAS las divisas: 1.234,56 € · 1.234,56 US$.
 *
 * Antes el USD salía en inglés ($1,234.56) por una decisión deliberada de
 * Instinct; Nico la revocó (WhatsApp, 29-oct-2026: «Soluciona esos 5») para no
 * mezclar «$1,500.00» con porcentajes es-ES («+1,69 %») en la misma pantalla.
 */
export function formatMoney(
  value: NumericInput,
  currency = 'USD',
  options: Intl.NumberFormatOptions = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  return formatCurrencyParts(parsed, currency, {
    maximumFractionDigits: MONEY_MAX_FRACTION_DIGITS,
    useGrouping: 'always',
    ...options,
  }, locale);
}

/**
 * Precio en es-ES para todas las divisas (93,90 US$ · 93,90 €).
 * Decimales dinámicos: los valores muy pequeños (microcaps,
 * abs < 0,01) necesitan más de 2 decimales para no salir como "0,00 US$"
 * cuando el precio real es distinto de cero (F35, SANW 0,0011 US$).
 * Por debajo de 0,01 se usan dígitos significativos en vez de decimales fijos.
 * Y el tramo penny 0,01–1 tampoco cabe en 2 decimales: 0,0149 y 0,0104
 * salían ambos «0,01 US$» y 0,1234 «0,12» (un 3 % de error de lectura
 * junto a un margen calculado con la cifra real). Hasta 1 se enseñan
 * hasta 4 decimales, recortando ceros: 0,50 sigue «0,50».
 */
export function formatPrice(
  value: NumericInput,
  currency = 'USD',
  options: Intl.NumberFormatOptions = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  const abs = Math.abs(parsed);
  // Cordura de tick: por debajo de media diezmilésima no hay precio
  // negociable; es ruido de resta (ASTS premercado: -0,0000003052 US$ junto
  // a 0,00 %). Se pinta cero sin signo, nunca la resta cruda. Las microcaps
  // reales (0,0011 US$) quedan por encima y conservan sus decimales.
  if (parsed !== 0 && abs < 0.00005) {
    return formatCurrencyParts(0, currency, { useGrouping: 'always', minimumFractionDigits: 2, maximumFractionDigits: 2, ...options }, locale);
  }
  const small = parsed !== 0 && abs < 0.01;
  const penny = !small && abs < 1;
  return formatCurrencyParts(parsed, currency, {
    useGrouping: 'always',
    ...(small
      ? { maximumSignificantDigits: 4 }
      : penny
        ? { minimumFractionDigits: 2, maximumFractionDigits: 4 }
        : { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    ...options,
  }, locale);
}

/**
 * Variación absoluta de precio con signo y cordura de decimales: máximo 4
 * decimales (penny stocks) y cero sin signo bajo medio céntimo. Antes la
 * fila reusaba formatPrice y una resta de premercado salía
 * «-0,0000003052 US$» junto a «0,00 %»: ilegible y contradictorio.
 * Sin divisa verificada, número pelado con signo (nunca US$ asumido).
 */
export function formatPriceChange(
  value: NumericInput,
  currency: string | null | undefined,
  locale: Locale = DEFAULT_LOCALE,
): string | null {
  const parsed = toFinite(value);
  if (parsed === null) return null;
  const shown = Math.abs(parsed) < 0.005 ? 0 : parsed;
  const sign = shown > 0 ? '+' : shown < 0 ? '−' : '';
  const abs = Math.abs(shown);
  const digits = abs !== 0 && abs < 1
    ? { minimumFractionDigits: 2, maximumFractionDigits: 4 }
    : { minimumFractionDigits: 2, maximumFractionDigits: 2 };
  return currency
    ? `${sign}${formatCurrencyParts(abs, currency, { useGrouping: 'always', ...digits }, locale)}`
    : `${sign}${formatNumber(abs, digits, undefined, locale)}`;
}

/**
 * Cifra compacta en español (1,2 M · 3,4 mil M) para métricas y market caps.
 *
 * Intl es-ES con notation "compact" es inconsistente para miles de millones:
 * 9.447.000.000 se renderiza como "9447 M" mientras que 416.160.000.000 sale
 * como "416,16 mil M" (B18). Aquí la escala se fija siempre: millones como
 * "M" y miles de millones como "mil M", con decimales es-ES.
 */
export function formatCompact(
  value: NumericInput,
  options: Intl.NumberFormatOptions = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  const abs = Math.abs(parsed);
  const { maximumFractionDigits = 2, ...rest } = options;
  if (locale === 'en') {
    // en-US sí renderiza la escala compacta de forma consistente («4.9B»),
    // así que no hace falta la escala fija «mil M» del español.
    return visibleIntlSpaces(new Intl.NumberFormat('en-US', {
      notation: 'compact',
      maximumFractionDigits,
      useGrouping: 'always',
      signDisplay: 'negative',
      ...rest,
    }).format(parsed));
  }
  // La escala se elige con la cifra YA redondeada (ECMA-402, notation
  // «compact»): 999.999.999 redondea a 1.000 M y debe salir «1 mil M».
  const digits = Math.min(Math.max(Math.trunc(maximumFractionDigits), 0), 20);
  const roundsTo = (scaled: number) => Number(scaled.toFixed(digits));
  // Billones (10^12): «3.414 mil M» se leía como tres mil cuatrocientos
  // (visto en prod, capitalización de GOOGL). A partir de 1e12 la escala va
  // en palabras (Intl compactDisplay long), no con «B»: en español «B» se lee
  // como billion (10^9) en inglés aunque la cifra sea 10^12.
  if (abs >= 1e12 || roundsTo(abs / 1e9) >= 1000) {
    return visibleIntlSpaces(new Intl.NumberFormat(intlLocale(locale), {
      notation: 'compact',
      compactDisplay: 'long',
      maximumFractionDigits,
      useGrouping: 'always',
      signDisplay: 'negative',
      ...rest,
    }).format(parsed));
  }
  if (abs >= 1e9 || roundsTo(abs / 1e6) >= 1000) {
    return `${formatNumber(parsed / 1e9, { maximumFractionDigits, ...rest }, fallback, locale)} mil M`;
  }
  if (abs >= 1e6 || roundsTo(abs) >= 1e6) {
    return `${formatNumber(parsed / 1e6, { maximumFractionDigits, ...rest }, fallback, locale)} M`;
  }
  return visibleIntlSpaces(new Intl.NumberFormat(intlLocale(locale), {
    notation: 'compact',
    maximumFractionDigits,
    useGrouping: 'always',
    signDisplay: 'negative',
    ...rest,
  }).format(parsed));
}

/** Símbolo localizado de una divisa; p para peniques, código si Intl no la conoce. */
export function currencySymbolEs(currency: string, locale: Locale = DEFAULT_LOCALE): string {
  if (isPence(currency)) return 'p';
  try {
    const part = new Intl.NumberFormat(intlLocale(locale), { style: 'currency', currency })
      .formatToParts(1)
      .find((p) => p.type === 'currency');
    return part?.value ?? currency;
  } catch {
    return currency;
  }
}

/**
 * Importe compacto en es-ES con la escala fija de formatCompact y el símbolo
 * detrás: «4,87 mil M US$», «35,7 M €». Sustituye a la escala inglesa
 * ($4.87B) que usaba el USD (decisión revocada por Nico el 29-oct-2026).
 */
export function formatMoneyCompact(
  value: NumericInput,
  currency: string,
  options: Intl.NumberFormatOptions = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  if (locale === 'en') {
    // Peniques: Intl leía «GBp» como libras («£1.20B», x100); cifra y «p».
    if (isPence(currency)) {
      return `${formatCompact(parsed, { maximumFractionDigits: 2, ...options }, fallback, locale)} p`;
    }
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      notation: 'compact',
      maximumFractionDigits: 2,
      signDisplay: 'negative',
      ...options,
    }).format(parsed);
  }
  return `${formatCompact(parsed, { maximumFractionDigits: 2, ...options }, fallback, locale)} ${currencySymbolEs(currency, locale)}`;
}

/**
 * Capitalización en USD, compacta en es-ES («4,87 mil M US$»).
 * Solo presentación: el llamante garantiza que el importe ya está en dólares.
 * No usar para volúmenes o cantidades de acciones.
 */
export function formatMarketCapUsd(value: NumericInput, fallback?: string, locale: Locale = DEFAULT_LOCALE): string {
  return formatMoneyCompact(value, 'USD', {}, fallback, locale);
}

/**
 * Porcentaje en español. Por defecto `value` es ratio (0.15 -> 15,0 %);
 * con `fromRatio: false` ya viene en tanto por ciento (15 -> 15,0 %).
 */
/**
 * Capitalización en la divisa real de la compañía (backend research la
 * conoce; USD solo cuando la divisa consta como USD). Compacta.
 */
export function formatMarketCap(value: NumericInput, currency: string | null, fallback?: string, locale: Locale = DEFAULT_LOCALE): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  // Sin divisa real no se asume USD: numero compacto pelado, sin simbolo, con
  // la escala es-ES fija (Intl compacto daba «9447 M», B18).
  if (!currency) return formatCompact(parsed, { maximumFractionDigits: 2 }, fallback, locale);
  // Todas las divisas con la escala es-ES fija de formatMoneyCompact: en EUR
  // salía «9447 M €» (Intl compacto, B18) y los peniques (GBp) como «GBP».
  if (isPence(currency) || isValidCurrencyCode(currency.toUpperCase())) {
    return formatMoneyCompact(parsed, isPence(currency) ? currency : currency.toUpperCase(), {}, fallback, locale);
  }
  return formatCompact(parsed, { maximumFractionDigits: 2 }, fallback, locale);
}

export function formatPercent(
  value: NumericInput,
  { fromRatio = true, digits = 1, signDisplay }: { fromRatio?: boolean; digits?: number; signDisplay?: 'auto' | 'always' | 'never' } = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  const rawRatio = fromRatio ? parsed : parsed / 100;
  // A displayed zero is neutral, even if a tiny signed value rounds to zero.
  const roundedZero = Math.abs(rawRatio * 100) < 0.5 * 10 ** -digits;
  const ratio = roundedZero ? 0 : rawRatio;
  return visibleIntlSpaces(new Intl.NumberFormat(intlLocale(locale), {
    style: 'percent',
    // Miles siempre agrupados: el defecto es-ES deja 4 cifras sin separador
    // («1234,5 %» junto a «12.345,6 %» en la misma columna).
    useGrouping: 'always',
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    ...(signDisplay ? { signDisplay: roundedZero && signDisplay === 'always' ? 'auto' : signDisplay } : {}),
  }).format(ratio));
}

/**
 * Par de divisas legible: el código crudo del proveedor («EURUSD=X»,
 * «EURUSD») no es copy de UI. Solo se reescribe si AMBAS patas son códigos
 * ISO 4217 válidos y distintos; cualquier otra cosa se devuelve tal cual
 * (un ticker de 6 letras no se disfraza de cruce).
 */
export function formatFxPair(symbol: string | null | undefined): string {
  if (!symbol) return '';
  const raw = symbol.trim().toUpperCase();
  const match = /^([A-Z]{3})\/?([A-Z]{3})(?:=X)?$/.exec(raw);
  if (!match) return symbol.trim();
  const [, base, quote] = match;
  return base !== quote && isValidCurrencyCode(base) && isValidCurrencyCode(quote)
    ? `${base}/${quote}`
    : symbol.trim();
}

/**
 * Tipo de cambio con su unidad, nunca la cifra pelada: EUR/USD 1,1734 se
 * lee «1,1734 USD por 1 EUR» (la cotización es divisa cotizada por unidad
 * de la base). Sin par válido o sin cifra finita/positiva: N/D, no se
 * inventa la dirección del cruce.
 */
export function formatFxRate(
  value: NumericInput,
  pair: string | null | undefined,
  { digits = 4 }: { digits?: number } = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  const readable = formatFxPair(pair);
  const [base, quote] = readable.split('/');
  if (parsed === null || parsed <= 0 || !base || !quote) return fallback ?? naFor(locale);
  const amount = formatNumber(parsed, { minimumFractionDigits: digits, maximumFractionDigits: digits }, fallback, locale);
  return locale === 'en' ? `${amount} ${quote} per 1 ${base}` : `${amount} ${quote} por 1 ${base}`;
}

/**
 * Hora de reloj visible: un instante (Date, timestamp o ISO con hora) se
 * pinta en Europe/Madrid y una hora de pared del backend («2:30 PM»,
 * «14:30», «8:30») se normaliza sin cambiar de zona (la etiqueta de zona
 * la pone quien llama, p. ej. «ET»). En es-ES siempre 24 h con dos
 * dígitos («14:30»); nunca «2:30 PM» en una interfaz en español.
 */
export function formatClockTime(
  value: string | number | Date | null | undefined,
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const miss = fallback ?? naFor(locale);
  if (value === null || value === undefined || value === '') return miss;
  const wall = typeof value === 'string'
    ? /^(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp])\.?[Mm]\.?$/.exec(value.trim())
      ?? /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(value.trim())
    : null;
  if (wall) {
    let hour = Number(wall[1]);
    const minute = Number(wall[2]);
    const period = wall[3]?.toUpperCase();
    if (minute > 59 || hour > (period ? 12 : 23) || (period && hour < 1)) return miss;
    if (period) hour = period === 'P' ? (hour % 12) + 12 : hour % 12;
    if (locale === 'en') {
      const suffix = hour >= 12 ? 'PM' : 'AM';
      return `${hour % 12 || 12}:${String(minute).padStart(2, '0')} ${suffix}`;
    }
    return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
  }
  const date = toDate(value);
  if (!date) return miss;
  return visibleIntlSpaces(new Intl.DateTimeFormat(intlLocale(locale), {
    timeZone: USER_TZ,
    hour: locale === 'en' ? 'numeric' : '2-digit',
    minute: '2-digit',
    ...(locale === 'en' ? {} : { hourCycle: 'h23' as const, hour12: false }),
  }).format(date));
}

/**
 * Tipo macro oficial ya en puntos porcentuales (4,3 -> «4,30 %»): se
 * conservan los decimales que publica la fuente con un tope de 2; los
 * flotantes de upstream («10,2500000001 %») no se pintan en crudo.
 */
export function formatMacroRate(
  value: NumericInput,
  { minDigits = 1 }: { minDigits?: number } = {},
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null) return fallback ?? naFor(locale);
  const [mantissa, exponent = '0'] = String(parsed).toLowerCase().split('e');
  const sourceDecimals = (mantissa.split('.')[1]?.length ?? 0) - Number(exponent);
  const digits = Math.min(2, Math.max(Math.min(Math.max(minDigits, 0), 2), sourceDecimals));
  return formatPercent(parsed, { fromRatio: false, digits }, fallback, locale);
}

/** Meses en inglés que el backend cuela en textos ya formateados. */
const EN_MONTHS_ES: Record<string, { short: string; long: string; month: number }> = {
  january: { short: 'ene', long: 'enero', month: 1 }, jan: { short: 'ene', long: 'enero', month: 1 },
  february: { short: 'feb', long: 'febrero', month: 2 }, feb: { short: 'feb', long: 'febrero', month: 2 },
  march: { short: 'mar', long: 'marzo', month: 3 }, mar: { short: 'mar', long: 'marzo', month: 3 },
  april: { short: 'abr', long: 'abril', month: 4 }, apr: { short: 'abr', long: 'abril', month: 4 },
  may: { short: 'may', long: 'mayo', month: 5 },
  june: { short: 'jun', long: 'junio', month: 6 }, jun: { short: 'jun', long: 'junio', month: 6 },
  july: { short: 'jul', long: 'julio', month: 7 }, jul: { short: 'jul', long: 'julio', month: 7 },
  august: { short: 'ago', long: 'agosto', month: 8 }, aug: { short: 'ago', long: 'agosto', month: 8 },
  september: { short: 'sept', long: 'septiembre', month: 9 }, sept: { short: 'sept', long: 'septiembre', month: 9 },
  sep: { short: 'sept', long: 'septiembre', month: 9 },
  october: { short: 'oct', long: 'octubre', month: 10 }, oct: { short: 'oct', long: 'octubre', month: 10 },
  november: { short: 'nov', long: 'noviembre', month: 11 }, nov: { short: 'nov', long: 'noviembre', month: 11 },
  december: { short: 'dic', long: 'diciembre', month: 12 }, dec: { short: 'dic', long: 'diciembre', month: 12 },
};
const EN_MONTH_RE = 'January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec';

/**
 * Texto ya formateado por el backend, normalizado al pintarlo en es-ES:
 * importe y divisa con espacio («44,85 GBP», no «44,85GBP»), porcentaje
 * con espacio, hora AM/PM a 24 h, fecha mm/dd/aaaa inequívoca
 * (segundo componente > 12) a dd/mm/aaaa, meses en inglés
 * («December 15, 2026» -> «15 dic 2026»), importes en-US inequívocos
 * («1,234.56», «44.85 GBP», «$44.85», «15.0%» -> coma decimal es-ES),
 * años agrupados tras un mes («15 dic 2.026» -> «15 dic 2026»), fechas
 * ISO peladas («2026-12-15» -> «15 dic 2026», «2026-12» -> «diciembre
 * de 2026») e instantes ISO con zona («2026-12-15T13:30:00Z») en hora
 * de Madrid. También la jerga de periodo y de fecha de referencia:
 * «as of 15 dic 2026» -> «a fecha de 15 dic 2026», «Q3 2026» ->
 * «3.er trimestre de 2026», «FY2026» -> «ejercicio 2026», el código de
 * divisa delante («USD 44.85» -> «44,85 USD») y la escala inglesa
 * («$1.2B» -> «1,2 mil M US$», como formatMoneyCompact). Un día
 * imposible en inglés («Feb 31, 2026») se deja tal cual, igual que el
 * ISO imposible: no se inventa otra fecha.
 * No reinterpreta cifras ambiguas: un «1.234» suelto puede ser miles
 * es-ES y se deja tal cual; el punto decimal solo se convierte con
 * divisa/% pegado o con miles en-US delante.
 */
export function normalizeVisibleFormat(text: string, locale: Locale = DEFAULT_LOCALE): string {
  const spaced = visibleIntlSpaces(text);
  if (locale === 'en') return spaced;
  const normalized = spaced
    // Cruce crudo del proveedor: «EURUSD=X» -> «EUR/USD» (solo patas ISO
    // válidas; formatFxPair decide y lo demás queda tal cual).
    .replace(/\b[A-Z]{6}=X\b/g, (match) => formatFxPair(match))
    // Año agrupado tras palabra de ejercicio: «ejercicio 2.026»,
    // «año 2.026», «informe fiscal 2.026» -> sin separador. Un conteo
    // «2.026» suelto conserva su separador de miles.
    .replace(/\b(ejercicio|año|informe(?:\s+fiscal)?|renta)(\s+)([12])\.(\d{3})\b/gi,
      (match, word: string, glue: string, head: string, tail: string) => {
        const year = Number(`${head}${tail}`);
        return year >= 1900 && year <= 2099 ? `${word}${glue}${year}` : match;
      })
    // Instante ISO con zona: se pinta en Europe/Madrid, nunca en UTC crudo.
    .replace(/\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})\b/g, (match) => {
      const date = new Date(match.replace(' ', 'T'));
      if (Number.isNaN(date.getTime())) return match;
      return visibleIntlSpaces(new Intl.DateTimeFormat(FORMAT_LOCALE, {
        timeZone: USER_TZ, day: 'numeric', month: 'short', year: 'numeric',
        hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
      }).format(date));
    })
    // Fecha ISO pelada en texto del backend: día de calendario literal,
    // nunca «2026-12-15» crudo junto a fechas ya en es-ES. Día imposible
    // (2026-02-31) se deja tal cual: no se inventa otra fecha.
    .replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (match) => {
      const literal = dateOnlyLiteral(match);
      if (!literal) return match;
      return visibleIntlSpaces(new Intl.DateTimeFormat(FORMAT_LOCALE, {
        timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric',
      }).format(literal));
    })
    // Periodo ISO «2026-12» -> «diciembre de 2026» (mes 01-12 válido).
    .replace(/\b(\d{4})-(0[1-9]|1[0-2])\b(?!-)/g, (match, year: string, month: string) => {
      const literal = dateOnlyLiteral(`${year}-${month}-01`);
      if (!literal) return match;
      return visibleIntlSpaces(new Intl.DateTimeFormat(FORMAT_LOCALE, {
        timeZone: 'UTC', month: 'long', year: 'numeric',
      }).format(literal));
    })
    // «December 15, 2026» / «Dec 15, 2026» -> «15 dic 2026».
    .replace(new RegExp(`\\b(${EN_MONTH_RE})\\.?\\s+(\\d{1,2})(?:st|nd|rd|th)?,?\\s+(\\d{4})\\b`, 'gi'),
      (match, month: string, day: string, year: string) => {
        const es = EN_MONTHS_ES[month.toLowerCase()];
        return es && isRealCalendarDay(Number(year), es.month, Number(day))
          ? `${Number(day)} ${es.short} ${year}`
          : match;
      })
    // «15 December 2026» -> «15 dic 2026».
    .replace(new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?\\s+(${EN_MONTH_RE})\\.?\\s+(\\d{4})\\b`, 'gi'),
      (match, day: string, month: string, year: string) => {
        const es = EN_MONTHS_ES[month.toLowerCase()];
        return es && isRealCalendarDay(Number(year), es.month, Number(day))
          ? `${Number(day)} ${es.short} ${year}`
          : match;
      })
    // «December 2026» -> «diciembre de 2026» (sin día no hay forma corta).
    // Sin día delante: el «15 mar 2026» de arriba no se reconvierte a
    // «15 marzo de 2026» (mar/may/feb/sep/jun/jul/oct/nov son a la vez
    // abreviatura es-ES y en-US; dic/ene/abr/ago salían cortos).
    .replace(new RegExp(`(?<!\\d{1,2}\\s)\\b(${EN_MONTH_RE})\\.?\\s+(\\d{4})\\b`, 'gi'),
      (match, month: string, year: string) => {
        const es = EN_MONTHS_ES[month.toLowerCase()];
        return es ? `${es.long} de ${year}` : match;
      })
    // Escala inglesa con divisa: «$1.2B» -> «1,2 mil M US$», «€2.5bn» ->
    // «2,5 mil M €», «1.2B USD» -> «1,2 mil M USD», «$3.4M» -> «3,4 M
    // US$» y «$1.2 trillion» -> «1,2 billones US$» (billón es-ES = 10^12,
    // la misma escala que formatCompact). Sin divisa no se toca: una «B»
    // suelta puede ser otra cosa.
    .replace(/(US\$|\$|€|£)\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,4}))?\s*(trillion|billion|bn|B|M)\b/g,
      (_match, symbol: string, whole: string, decimals: string | undefined, scale: string) => {
        const amount = `${whole.replace(/,/g, '.')}${decimals ? `,${decimals}` : ''}`;
        const unit = scale === 'M' ? 'M' : scale === 'trillion' ? 'billones' : 'mil M';
        return `${amount} ${unit} ${symbol === '$' ? 'US$' : symbol}`;
      })
    .replace(/\b(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,4}))?\s*(trillion|billion|bn|B|M)\s+(GBP|USD|EUR|CHF|JPY|CAD|AUD)\b/g,
      (_match, whole: string, decimals: string | undefined, scale: string, currency: string) => {
        const amount = `${whole.replace(/,/g, '.')}${decimals ? `,${decimals}` : ''}`;
        const unit = scale === 'M' ? 'M' : scale === 'trillion' ? 'billones' : 'mil M';
        return `${amount} ${unit} ${currency}`;
      })
    // Código de divisa delante: «USD 44.85» -> «44,85 USD», «EUR 1,234.56»
    // -> «1.234,56 EUR» (también en minúsculas: «usd 44.85»).
    .replace(/\b(USD|EUR|GBP|CHF|JPY|CAD|AUD)\s+(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,4}))?\b/gi,
      (match, currency: string, whole: string, decimals: string | undefined) =>
        // «USD 2026» sin decimales puede ser el año: no se agrupa a «2.026».
        !decimals && /^(19|20)\d{2}$/.test(whole)
          ? match
          : `${whole.replace(/,/g, '.')}${decimals ? `,${decimals}` : ''} ${currency.toUpperCase()}`)
    // Divisa delante: «$44.85» -> «44,85 US$»; «€44.85» -> «44,85 €».
    .replace(/(US\$|\$|€|£)\s*(\d{1,3}(?:,\d{3})+|\d+)\.(\d{1,4})\b/g,
      (_match, symbol: string, whole: string, decimals: string) =>
        `${whole.replace(/,/g, '.')},${decimals} ${symbol === '$' ? 'US$' : symbol}`)
    // Miles en-US con decimal: «1,234,567.89» -> «1.234.567,89» (inequívoco).
    .replace(/\b(\d{1,3}(?:,\d{3})+)\.(\d+)\b/g,
      (_match, whole: string, decimals: string) => `${whole.replace(/,/g, '.')},${decimals}`)
    // Decimal con punto pegado a divisa o %: «44.85 GBP» -> «44,85 GBP».
    .replace(/\b(\d+)\.(\d{1,4})\s*(GBP|USD|EUR|CHF|JPY|CAD|AUD|US\$|€|£|%)(?![\w%])/gi,
      (_match, whole: string, decimals: string, currency: string) =>
        `${whole},${decimals} ${currency === '%' || currency.length === 1 ? currency : currency.toUpperCase()}`)
    // Miles en-US sin decimal con divisa: «$1,234» -> «1.234 US$» y
    // «1,234 USD» -> «1.234 USD». Van DESPUÉS del decimal con punto: si
    // fueran antes, «1.234 US$» se reinterpretaría como decimal «1,234».
    // «$44» sin miles ya es legible y no se reordena.
    .replace(/(US\$|\$|€|£)\s*(\d{1,3}(?:,\d{3})+)\b/g,
      (_match, symbol: string, whole: string) =>
        `${whole.replace(/,/g, '.')} ${symbol === '$' ? 'US$' : symbol}`)
    .replace(/\b(\d{1,3}(?:,\d{3})+)\s*(GBP|USD|EUR|CHF|JPY|CAD|AUD|US\$|€|£)(?![\w%])/gi,
      (_match, whole: string, currency: string) =>
        `${whole.replace(/,/g, '.')} ${currency.length === 1 ? currency : currency.toUpperCase()}`)
    // Año agrupado tras un mes: «15 dic 2.026» / «diciembre de 2.026».
    // Solo 19xx/20xx: un conteo «2.026» suelto conserva su separador.
    .replace(/\b(ene|feb|mar|abr|may|jun|jul|ago|sept?|oct|nov|dic|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)(\.?)((?:\s+de)?\s+)([12])\.(\d{3})\b/gi,
      (match, month: string, dot: string, glue: string, head: string, tail: string) => {
        const year = Number(`${head}${tail}`);
        return year >= 1900 && year <= 2099 ? `${month}${dot}${glue}${year}` : match;
      })
    .replace(/(\d)(GBP|USD|EUR|CHF|JPY|CAD|AUD|US\$|€|£|%)(?![\w%])/g, '$1 $2')
    .replace(/\b(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp])\.?[Mm]\.?(?![A-Za-z0-9])/g, (match, h: string, m: string, sec: string | undefined, period: string) => {
      const hour = Number(h);
      if (hour < 1 || hour > 12 || Number(m) > 59 || (sec !== undefined && Number(sec) > 59)) return match;
      const h24 = period.toUpperCase() === 'P' ? (hour % 12) + 12 : hour % 12;
      return `${String(h24).padStart(2, '0')}:${m}${sec ? `:${sec}` : ''}`;
    })
    // Año agrupado en fecha numérica: «15/12/2.026» -> «15/12/2026».
    .replace(/\b(\d{1,2}\/\d{1,2}\/)([12])\.(\d{3})\b/g, (match, prefix: string, head: string, tail: string) => {
      const year = Number(`${head}${tail}`);
      return year >= 1900 && year <= 2099 ? `${prefix}${year}` : match;
    })
    .replace(/\b(\d{1,2})\/(\d{1,2})\/(\d{4})\b/g, (match, a: string, b: string, year: string) =>
      Number(a) <= 12 && Number(b) > 12 && Number(b) <= 31
        ? `${b.padStart(2, '0')}/${a.padStart(2, '0')}/${year}`
        : match)
    // Jerga de periodo: «Q3 2026» / «Q3 FY2026» -> «3.er trimestre de
    // 2026», «H1 2026» -> «1.er semestre de 2026», «FY2026» -> «ejercicio
    // 2026». Solo con año de 4 cifras detrás: un «Q3» suelto puede ser un
    // modelo o una clave y no se reescribe.
    .replace(/\bQ([1-4])\s+(?:FY\s?)?(\d{4})\b/g,
      (_match, quarter: string, year: string) =>
        `${quarter}${quarter === '1' || quarter === '3' ? '.er' : '.º'} trimestre de ${year}`)
    .replace(/\bH([12])\s+(?:FY\s?)?(\d{4})\b/g,
      (_match, half: string, year: string) =>
        `${half}${half === '1' ? '.er' : '.º'} semestre de ${year}`)
    .replace(/\bFY\s?(\d{4})\b/g, 'ejercicio $1')
    // «as of» delante de una fecha ya en es-ES: «a fecha de 15 dic 2026»
    // (o del mes largo: «a fecha de diciembre de 2026»).
    .replace(/\b([Aa])s of(?=\s+(?:\d|(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b))/g,
      (_match, head: string) => (head === 'A' ? 'A fecha de' : 'a fecha de'));
  // Decimales crudos de flotante («12.345678 %», «0,123456789»,
  // «1.234,567891 €», «1.23e-7»): el backend serializa Decimal/float con
  // 6+ decimales y las reglas de arriba solo convierten hasta 4, así que
  // la cifra salía en crudo, con punto decimal en una UI en español. Con
  // 5+ decimales no hay precisión declarada que preservar: se acota como
  // el resto de la UI (porcentaje a 2, importe según magnitud como
  // formatPrice, cifra pelada a 4).
  const capDecimals = (value: number, unit: string): string => {
    const digits = unit === '%'
      ? 2
      : unit
        ? (Math.abs(value) !== 0 && Math.abs(value) < 1 ? 4 : 2)
        : 4;
    // Con unidad, decimales fijos como formatPercent/formatMoney
    // («-0,80 %», «1.234,50 €»); pelada, sin ceros de relleno.
    return formatNumber(value, {
      minimumFractionDigits: unit ? digits : 0,
      maximumFractionDigits: digits,
    });
  };
  return normalized
    // Notación científica de flotante («1.23e-7», «5e-07», «1,5e9»). Sin
    // decimal ni exponente negativo («1e5») puede ser un modelo: no se toca.
    .replace(/(?<![\w.,:-])(-?\d+(?:[.,]\d+)?)e([+-]?\d+)(?![\w])/gi,
      (match: string, mantissa: string, exponent: string) => {
        if (!/[.,]/.test(mantissa) && !exponent.startsWith('-')) return match;
        const value = Number(`${mantissa.replace(',', '.')}e${exponent}`);
        if (!Number.isFinite(value)) return match;
        return formatNumber(value, Math.abs(value) !== 0 && Math.abs(value) < 0.0001
          ? { maximumSignificantDigits: 4 }
          : { maximumFractionDigits: 4 });
      })
    // Decimal es/en con 5+ decimales, con o sin unidad detrás. La versión
    // («1.23456.7») y la hora con fracción («14:30:45.123456») no se tocan.
    .replace(/(?<![\w.,:])(-?\d{1,3}(?:\.\d{3})+|-?\d+)([.,])(\d{5,})(?!\d|\.\d)(\s*(?:%|GBP|USD|EUR|CHF|JPY|CAD|AUD|US\$|€|£))?/gi,
      (match: string, whole: string, separator: string, decimals: string, suffix: string | undefined) => {
        // «1.234,56789»: miles es + coma decimal. Punto con grupo de miles
        // delante («1.234.56789») es ambiguo: no se reinterpreta.
        if (separator === '.' && whole.includes('.')) return match;
        const value = Number(`${whole.replace(/\./g, '')}.${decimals}`);
        if (!Number.isFinite(value)) return match;
        const unit = suffix?.trim() ?? '';
        const shownUnit = unit === '%' || unit.length === 1 ? unit : unit.toUpperCase();
        return `${capDecimals(value, unit)}${unit ? ` ${shownUnit}` : ''}`;
      });
}

export type ChangeDirection = 'up' | 'down' | 'neutral';

/** Dirección de un % de cambio con la misma frontera redondeada que changeToneClass. */
export function changeDirection(changePct: number | null): ChangeDirection {
  if (changePct === null || !Number.isFinite(changePct) || Math.abs(changePct) < 0.005) return 'neutral';
  return changePct > 0 ? 'up' : 'down';
}

/**
 * Tono para una variación en % pintada con 2 decimales: «text-good»/«text-bad»
 * solo si lo que se verá no es cero. |x| < 0,005 se pinta «0,00 %» y se trata
 * neutro («text-gray-500», como el N/D): nunca un 0,00 % en verde o en rojo.
 * Misma frontera que el «displayed zero is neutral» de formatPercent.
 */
export function changeToneClass(changePct: number | null, invert = false): string {
  const direction = changeDirection(changePct);
  if (direction === 'neutral') return 'text-gray-500';
  // Semántica de riesgo (VIX): subir es más volatilidad, no una buena
  // noticia; el tono se invierte sin tocar el signo pintado.
  const good = invert ? direction === 'down' : direction === 'up';
  return good ? 'text-good' : 'text-bad';
}

/**
 * Conteo con concordancia es-ES: formatCountEs(1, 'posición', 'posiciones')
 * -> «1 posición»; formatCountEs(5, 'posición', 'posiciones') ->
 * «5 posiciones». El número lleva separador de miles es-ES.
 */
export function formatCountEs(value: number, singular: string, pluralForm: string, locale: Locale = DEFAULT_LOCALE): string {
  // La concordancia sigue a la cifra que se pinta (0,6 se pinta «1»): «1 día», nunca «1 días».
  const shown = Number.isFinite(value) ? Math.abs(Math.round(value)) : value;
  return `${formatNumber(value, { maximumFractionDigits: 0 }, undefined, locale)} ${shown === 1 ? singular : pluralForm}`;
}

/**
 * Año visible sin separador de miles: «2026», nunca «2.026». formatNumber
 * agrupa siempre (también 4 cifras), así que un año que pasa por él se
 * leía como una cantidad; los años van por aquí.
 */
export function formatYear(
  value: NumericInput,
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const parsed = toFinite(value);
  if (parsed === null || !Number.isInteger(parsed)) return fallback ?? naFor(locale);
  return String(parsed);
}

/**
 * Fecha corta en español (23 sept 2026). Acepta Date, ISO o timestamp.
 * Sin `timeZone` por defecto: el comportamiento actual no cambia para los
 * call sites existentes; para fechas con zona definida usa `formatUserDate`
 * o `formatMarketDate`.
 */
export function formatDate(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const date = toDate(value);
  if (!date) return fallback ?? naFor(locale);
  // es-ES es 24 h: un hour12 del llamante pintaba «06:30 p. m.» en una UI
  // en español. En inglés se respeta lo que pida el llamante.
  const opts = locale !== 'en' && (options.hour || options.minute)
    ? { ...options, hourCycle: 'h23' as const, hour12: false }
    : options;
  return visibleIntlSpaces(new Intl.DateTimeFormat(intlLocale(locale), opts).format(date));
}

/**
 * Fecha numérica dd/mm/aaaa (es-ES; en orden local en inglés) para tablas y
 * vencimientos: sin mes en texto ni ambigüedad de orden. Un YYYY-MM-DD es
 * día de calendario literal, como en formatUserDate.
 */
export function formatDateNumeric(
  value: string | number | Date | null | undefined,
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  return formatUserDate(
    value,
    { day: '2-digit', month: '2-digit', year: 'numeric' },
    fallback,
    locale,
  );
}

/** Cadena de solo fecha `YYYY-MM-DD`: dia de calendario, no instante. */
const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * Fecha en la zona del mercado (cierre de una vela, fecha de cotización).
 *
 * Un string `YYYY-MM-DD` YA es el dia de calendario del mercado: se renderiza
 * literal (UTC fijo). Parsearlo como medianoche local y aplicar
 * America/New_York le RESTA UN DIA (medianoche en Madrid/UTC = tarde del dia
 * anterior en NY). Los instantes (ISO con hora, timestamps, Date) si se
 * convierten a la zona del mercado.
 */
export function formatMarketDate(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  if (typeof value === 'string' && DATE_ONLY_RE.test(value)) {
    const literal = dateOnlyLiteral(value);
    if (!literal) return fallback ?? naFor(locale);
    return new Intl.DateTimeFormat(intlLocale(locale), { ...options, timeZone: 'UTC' }).format(literal);
  }
  return formatDate(value, { ...options, timeZone: MARKET_TZ }, fallback, locale);
}

/**
 * Fecha en la zona del usuario (fechas de calendario propias).
 */
export function formatUserDate(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  // Un string YYYY-MM-DD ya ES el dia de calendario (asOf de una tesis,
  // fecha de transaccion): renderizarlo literal, sin pasar por ninguna zona
  // (medianoche local parseada + USER_TZ puede desplazar el dia).
  if (typeof value === 'string' && DATE_ONLY_RE.test(value)) {
    const literal = dateOnlyLiteral(value);
    if (!literal) return fallback ?? naFor(locale);
    return new Intl.DateTimeFormat(intlLocale(locale), { ...options, timeZone: 'UTC' }).format(literal);
  }
  return formatDate(value, { ...options, timeZone: USER_TZ }, fallback, locale);
}

/**
 * Fecha + hora en español (23 sept 2026, 18:30).
 */
export function formatDateTime(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  return formatDate(value, options, fallback, locale);
}

/** Fecha + hora en la zona del mercado (hora de cierre de sesión). */
export function formatMarketDateTime(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  return formatDate(value, { ...options, timeZone: MARKET_TZ }, fallback, locale);
}

/** Fecha + hora en la zona del usuario. */
/**
 * Etiqueta de fecha "generada el ..." para tesis y memos.
 *
 * Un timestamp PRESENTE pero invalido no debe caer en el fallback `NA`:
 * pintar "generada el N/D" enmascara un dato roto como si el dato
 * faltara. Guard explicito: fecha ausente o no parseable devuelve null
 * (la UI omite la etiqueta), solo una fecha valida se formatea.
 */
export function formatGeneratedDate(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' },
  locale: Locale = DEFAULT_LOCALE,
): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && !dateOnlyLiteral(value)) return null;
  const parsed = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return formatUserDate(parsed, options, undefined, locale);
}

export function formatUserDateTime(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions = {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  },
  fallback?: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  // "YYYY-MM-DD" es un día de calendario, no un instante: toDate() lo parsea como
  // medianoche en la zona del PROCESO (UTC en el servidor, Madrid en el navegador),
  // y al formatearlo en Madrid salía "02:00" en el SSR y "00:00" en el cliente
  // (React #418 en /risk, "Datos a fecha de"). Se pinta el día literal, sin hora.
  if (typeof value === 'string' && DATE_ONLY_RE.test(value)) {
    const literal = dateOnlyLiteral(value);
    if (!literal) return fallback ?? naFor(locale);
    const { hour: _hour, minute: _minute, second: _second, ...dayOnly } = options;
    return new Intl.DateTimeFormat(intlLocale(locale), { ...dayOnly, timeZone: 'UTC' }).format(literal);
  }
  return formatDate(value, { ...options, timeZone: USER_TZ }, fallback, locale);
}

/**
 * "Hoy" del usuario en `YYYY-MM-DD`, listo para `<input type="date">`.
 *
 * `new Date().toISOString().split('T')[0]` devuelve el día en UTC: entre las
 * 22:00 y las 00:00 Europe/Madrid el servidor (UTC) da el día de mañana y el
 * navegador da el de hoy, así que el default del input difiere entre el HTML
 * del servidor y la hidratación.
 */
export function todayLocal(date: Date = new Date()): string {
  // "Hoy" en la zona del USUARIO, no en la del proceso: con el servidor en
  // UTC y el navegador en Europe/Madrid, getFullYear()/getDate() daban dias
  // distintos entre el HTML del servidor y la hidratacion. `en-CA` rinde
  // YYYY-MM-DD directamente. Acepta el instante a evaluar para que el
  // validador compare contra el MISMO "hoy" que siembra el dialogo.
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: USER_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date);
}

/**
 * Antigüedad compacta estilo feed («22 h», «1 d»), para la fila de noticias
 * de Inicio (referencia Quartr, 1-nov-2026). `timestamp` viene en segundos.
 * null = no representable (fecha inválida o más de 6 días: el caller pinta la
 * fecha corta). `now` inyectable para no romper hidratación ni tests.
 */
export function formatAgeShort(
  timestamp: number | null | undefined,
  now: number = Date.now(),
  locale: Locale = DEFAULT_LOCALE,
): string | null {
  const seconds = toFinite(timestamp);
  if (seconds === null || seconds <= 0) return null;
  const diffInMinutes = Math.max(0, Math.floor((now - seconds * 1000) / 60_000));
  if (diffInMinutes < 1) return locale === 'en' ? 'now' : 'ahora';
  if (diffInMinutes < 60) return `${diffInMinutes} min`;
  const hours = Math.floor(diffInMinutes / 60);
  if (hours < 24) return locale === 'en' ? `${hours}h` : `${hours} h`;
  const days = Math.floor(hours / 24);
  if (days < 7) return locale === 'en' ? `${days}d` : `${days} d`;
  return null;
}

/**
 * Tiempo relativo en español ("hace 3 días", "hace 12 minutos").
 * `timestamp` viene en segundos (formato de APIs de noticias).
 *
 * `now` permite pasar el instante de referencia calculado en el servidor: sin
 * él, `Date.now()` dentro del render rompe la hidratación en client
 * components (el servidor y el navegador pueden caer en buckets distintos).
 */
export function formatTimeAgo(
  timestamp: number | string | Date | null | undefined,
  now: number | Date = Date.now(),
  locale: Locale = DEFAULT_LOCALE,
): string {
  const date =
    timestamp instanceof Date || typeof timestamp === 'string'
      ? toDate(timestamp)
      : toFinite(timestamp) !== null
        ? new Date(toFinite(timestamp)! * 1000)
        : null;
  if (!date) return naFor(locale);
  const reference = now instanceof Date ? now.getTime() : now;
  const diffInMs = reference - date.getTime();
  const diffInMinutes = Math.max(0, Math.floor(diffInMs / (1000 * 60)));
  const diffInHours = Math.floor(diffInMinutes / 60);
  const diffInDays = Math.floor(diffInHours / 24);
  if (locale === 'en') {
    if (diffInDays > 0) return `${diffInDays} ${diffInDays === 1 ? 'day' : 'days'} ago`;
    if (diffInHours >= 1) return `${diffInHours} ${diffInHours === 1 ? 'hour' : 'hours'} ago`;
    if (diffInMinutes >= 1) return `${diffInMinutes} ${diffInMinutes === 1 ? 'minute' : 'minutes'} ago`;
    return 'just now';
  }
  if (diffInDays > 0) return `hace ${diffInDays} ${diffInDays === 1 ? 'día' : 'días'}`;
  if (diffInHours >= 1) return `hace ${diffInHours} ${diffInHours === 1 ? 'hora' : 'horas'}`;
  if (diffInMinutes >= 1) {
    return `hace ${diffInMinutes} ${diffInMinutes === 1 ? 'minuto' : 'minutos'}`;
  }
  return 'ahora mismo';
}


/** Margen de seguridad para mostrar. MoS = (valor esperado - precio)/valor esperado, el estándar de Graham
 *  (no el potencial valor/precio - 1; base explícita en la UI): con un escenario base
 *  no positivo el numero (p. ej. -249 %) no es interpretable, asi que se muestra N/D
 *  en vez de un porcentaje que parece un dato. Por debajo de -100 % (precio
 *  más del doble del valor) se acota a «≤ -100 %»: el extremo exacto no
 *  aporta y se lee como imposible. */
export function marginOfSafetyDisplay(
    margin: number | string | null | undefined,
    base: number | string | null | undefined,
    locale: Locale = DEFAULT_LOCALE,
): string {
    const baseNum = typeof base === 'string' ? Number(base) : base;
    if (baseNum !== null && baseNum !== undefined && !Number.isNaN(baseNum) && baseNum <= 0) return naFor(locale);
    const m = typeof margin === 'string' ? Number(margin) : margin;
    if (m === null || m === undefined || Number.isNaN(m) || !Number.isFinite(m)) return naFor(locale);
    // Banda de plausibilidad 0,2x-5x (margen -400 %..+80 %, la de
    // plausibleSafetyMargin): fuera, el porcentaje no se publica como
    // cifra normal en ninguna superficie (tesis, memo, pública, PDF).
    if (m < -4 * (1 + 1e-9) || m > 0.8 * (1 + 1e-9)) return naFor(locale);
    if (m < -1) return `≤ ${formatPercent(-1, {}, naFor(locale), locale)}`;
    // Un margen no nulo nunca se trunca a «0,0 %»: decimales hasta ver
    // la primera cifra significativa (el 0 exacto sigue «0,0 %»).
    const percent = Math.abs(m * 100);
    const digits = percent === 0 || percent >= 0.05
      ? 1
      : Math.min(6, Math.ceil(-Math.log10(percent)));
    return formatPercent(m, { digits }, naFor(locale), locale);
}


const KEEP_UPPER = new Set(['ADR', 'ADS', 'ETF', 'REIT', 'SA', 'NV', 'AG', 'SE', 'ASA']);
const NAME_SUFFIXES: Record<string, string> = {
  INC: 'Inc', CORP: 'Corp', LTD: 'Ltd', PLC: 'plc', CO: 'Co', LLC: 'LLC', LP: 'LP',
  HOLDINGS: 'Holdings', GROUP: 'Group', TECHNOLOGIES: 'Technologies',
};

/**
 * Nombre de empresa legible: los proveedores a veces lo mandan todo en
 * mayúsculas («APPLE INC»). Si el nombre ya mezcla mayúsculas y minúsculas se
 * respeta tal cual; si viene todo en mayúsculas se pasa a «Apple Inc», dejando
 * las siglas de hasta tres letras (IBM, AMD) sin tocar.
 */
export function formatCompanyName(value: string | null | undefined, locale: Locale = DEFAULT_LOCALE): string {
  const raw = (value ?? '').trim();
  if (!raw) return naFor(locale);
  if (raw !== raw.toUpperCase()) return raw;
  const fixWord = (word: string): string => {
    if (!word) return word;
    if (NAME_SUFFIXES[word]) return NAME_SUFFIXES[word];
    // Finnhub recorta la descripción (~28 caracteres): «… LT» es «Ltd» cortado.
    if (KEEP_UPPER.has(word)) return word;
    if (word.length <= 3 || /[&\d]/.test(word)) return word;
    return word[0] + word.slice(1).toLowerCase();
  };
  const formatted = raw
    .split(/(\s+)/)
    .map((part) => {
      if (!part.trim()) return part;
      // respeta guiones y barras: «COCA-COLA» -> «Coca-Cola», «CORP/ADR» -> «Corp/ADR»
      return part
        .split(/([-/.,]+)/)
        .map((piece, idx) => (idx % 2 ? piece : fixWord(piece)))
        .join('');
    })
    .join('');
  // Solo la ÚLTIMA palabra, sin guion/barra delante: «… LT» es «Ltd» recortado.
  return /\s+LT$/.test(raw) ? formatted.replace(/\s+LT$/, ' Ltd') : formatted;
}

/** Entrada de fecha aceptada por las funciones de formato de fechas. */
export type FormatDateInput = string | number | Date | null | undefined;

/**
 * Funciones de formato ligadas a un locale concreto. Es la vía recomendada
 * en código con idioma activo: en servidor `await getFormat()` y en cliente
 * `useFormat()` (ambas en @/lib/i18n/server y @/lib/i18n/client).
 */
export type Formatters = {
  locale: Locale;
  /** Placeholder de valor ausente en el locale («N/D» / «N/A»). */
  na: string;
  /** Placeholder de flujo no corrido en el locale («No corrido» / «Not run»). */
  noCorrido: string;
  parseLocalizedNumber: (value: string) => number | null;
  parseLocalizedNumberDetailed: (
    value: string,
  ) => { ok: true; value: number } | { ok: false; error: LocalizedNumberError };
  formatNumberForInput: (value: number) => string;
  formatNumber: (value: NumericInput, options?: Intl.NumberFormatOptions, fallback?: string) => string;
  formatMoney: (value: NumericInput, currency?: string, options?: Intl.NumberFormatOptions, fallback?: string) => string;
  formatPrice: (value: NumericInput, currency?: string, options?: Intl.NumberFormatOptions, fallback?: string) => string;
  formatCompact: (value: NumericInput, options?: Intl.NumberFormatOptions, fallback?: string) => string;
  formatMoneyCompact: (value: NumericInput, currency: string, options?: Intl.NumberFormatOptions, fallback?: string) => string;
  formatMarketCapUsd: (value: NumericInput, fallback?: string) => string;
  formatMarketCap: (value: NumericInput, currency: string | null, fallback?: string) => string;
  formatPercent: (
    value: NumericInput,
    options?: { fromRatio?: boolean; digits?: number; signDisplay?: 'auto' | 'always' | 'never' },
    fallback?: string,
  ) => string;
  formatConfidence: (value: NumericInput, fallback?: string) => string;
  formatClockTime: (value: FormatDateInput, fallback?: string) => string;
  formatMacroRate: (value: NumericInput, options?: { minDigits?: number }, fallback?: string) => string;
  normalizeVisibleFormat: (text: string) => string;
  formatCount: (value: number, singular: string, pluralForm: string) => string;
  /** Año sin separador de miles («2026», nunca «2.026»). Opcional:
   * los mocks de Formatters en tests no lo traen todos. */
  formatYear?: (value: NumericInput, fallback?: string) => string;
  /** Par FX legible («EUR/USD»). Opcional: mocks antiguos de Formatters. */
  formatFxPair?: (symbol: string | null | undefined) => string;
  /** Tipo FX con unidad («1,1734 USD por 1 EUR»). Opcional, como formatYear. */
  formatFxRate?: (value: NumericInput, pair: string | null | undefined, options?: { digits?: number }, fallback?: string) => string;
  currencySymbol: (currency: string) => string;
  formatDate: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatDateNumeric: (value: FormatDateInput, fallback?: string) => string;
  formatMarketDate: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatUserDate: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatDateTime: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatMarketDateTime: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatUserDateTime: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions, fallback?: string) => string;
  formatGeneratedDate: (value: FormatDateInput, options?: Intl.DateTimeFormatOptions) => string | null;
  formatTimeAgo: (timestamp: number | string | Date | null | undefined, now?: number | Date) => string;
  marginOfSafety: (margin: number | string | null | undefined, base: number | string | null | undefined) => string;
  formatCompanyName: (value: string | null | undefined) => string;
  todayLocal: () => string;
};

/** Crea las funciones de formato ligadas a `locale` (por defecto es). */
export function createFormatters(locale: Locale = DEFAULT_LOCALE): Formatters {
  return {
    locale,
    na: naFor(locale),
    noCorrido: noCorridoFor(locale),
    parseLocalizedNumber: (value) => parseLocalizedNumber(value, locale),
    parseLocalizedNumberDetailed: (value) => parseLocalizedNumberDetailed(value, locale),
    formatNumberForInput: (value) => formatNumberForInput(value, locale),
    formatNumber: (value, options, fallback) => formatNumber(value, options, fallback, locale),
    formatMoney: (value, currency, options, fallback) => formatMoney(value, currency, options, fallback, locale),
    formatPrice: (value, currency, options, fallback) => formatPrice(value, currency, options, fallback, locale),
    formatCompact: (value, options, fallback) => formatCompact(value, options, fallback, locale),
    formatMoneyCompact: (value, currency, options, fallback) => formatMoneyCompact(value, currency, options, fallback, locale),
    formatMarketCapUsd: (value, fallback) => formatMarketCapUsd(value, fallback, locale),
    formatMarketCap: (value, currency, fallback) => formatMarketCap(value, currency, fallback, locale),
    formatPercent: (value, options, fallback) => formatPercent(value, options, fallback, locale),
    formatConfidence: (value, fallback) => formatConfidence(value, fallback, locale),
    formatClockTime: (value, fallback) => formatClockTime(value, fallback, locale),
    formatMacroRate: (value, options, fallback) => formatMacroRate(value, options, fallback, locale),
    normalizeVisibleFormat: (text) => normalizeVisibleFormat(text, locale),
    formatCount: (value, singular, pluralForm) => formatCountEs(value, singular, pluralForm, locale),
    formatYear: (value, fallback) => formatYear(value, fallback, locale),
    formatFxPair: (symbol) => formatFxPair(symbol),
    formatFxRate: (value, pair, options, fallback) => formatFxRate(value, pair, options, fallback, locale),
    currencySymbol: (currency) => currencySymbolEs(currency, locale),
    formatDate: (value, options, fallback) => formatDate(value, options, fallback, locale),
    formatDateNumeric: (value, fallback) => formatDateNumeric(value, fallback, locale),
    formatMarketDate: (value, options, fallback) => formatMarketDate(value, options, fallback, locale),
    formatUserDate: (value, options, fallback) => formatUserDate(value, options, fallback, locale),
    formatDateTime: (value, options, fallback) => formatDateTime(value, options, fallback, locale),
    formatMarketDateTime: (value, options, fallback) => formatMarketDateTime(value, options, fallback, locale),
    formatUserDateTime: (value, options, fallback) => formatUserDateTime(value, options, fallback, locale),
    formatGeneratedDate: (value, options) => formatGeneratedDate(value, options, locale),
    formatTimeAgo: (timestamp, now) => formatTimeAgo(timestamp, now, locale),
    marginOfSafety: (margin, base) => marginOfSafetyDisplay(margin, base, locale),
    formatCompanyName: (value) => formatCompanyName(value, locale),
    todayLocal,
  };
}
