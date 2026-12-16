import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { looksLikeTicker } from './ticker-shape';

/**
 * Validación de entrada de la comunidad de tesis (subir / compartir),
 * compartida por las server actions para que el error llegue claro y
 * antes de subir el archivo al motor: antes «1.000,50» se leía como
 * NaN («el precio debe ser mayor que cero»), una tesis de pago sin
 * precio solo fallaba tras el viaje al backend, el ticker «ZZZZNOPE»
 * o «Apple Inc» se guardaba tal cual y un archivo de 10 MB o un .zip
 * reventaba sin decir qué cambiar.
 */

// Alineado con el backend (MAX_DOCUMENT_BYTES = 15 MB en
// document_ingestion_service.py): la UI cortaba en 4 MB tesis que el
// motor acepta. El body de la server action admite 16 MB (next.config.ts)
// para que el multipart de un archivo de 15 MB no muera antes de llegar.
export const MAX_THESIS_FILE_BYTES = 15 * 1024 * 1024;
export const MAX_THESIS_PRICE_CENTS = 100_000;
export const THESIS_FILE_EXTENSIONS = [
  '.pdf', '.docx', '.epub', '.txt', '.md', '.markdown', '.html', '.htm',
  '.xlsx', '.csv', '.tsv', '.png', '.jpg', '.jpeg', '.webp',
] as const;

export type InputResult<T> = { ok: true; value: T } | { ok: false; error: string };

const ok = <T>(value: T): InputResult<T> => ({ ok: true, value });
const fail = <T>(error: string): InputResult<T> => ({ ok: false, error });

/**
 * Precio en euros tal como lo escribe una persona en España o en
 * inglés: «9», «9,00», «9.00», «1.000,50», «1,000.50», «9 €».
 * «1.000» a secas son mil euros (miles con punto), no un euro.
 */
export function parsePriceEurToCents(raw: string, locale: Locale = 'es'): InputResult<number> {
  const t = createTranslator(locale);
  const text = raw.trim().replace(/[€\s ]/g, '').replace(/^\+/, '');
  if (!text) return fail(t('errors.thesisInput.priceEmpty'));
  if (text.startsWith('-')) return fail(t('errors.thesisInput.pricePositive'));
  if (!/^[0-9.,]+$/.test(text)) {
    return fail(t('errors.thesisInput.priceNumber'));
  }
  let normalized: string;
  const hasDot = text.includes('.');
  const hasComma = text.includes(',');
  if (hasDot && hasComma) {
    // El último separador es el decimal; el otro, miles. Los miles deben
    // ser regulares o no estar: «1.2,50» (grupo de dos) es malformado, no
    // 1250 €; un entero sin agrupar («1234,56») sí vale.
    const commaLast = text.lastIndexOf(',') > text.lastIndexOf('.');
    const decimalAt = commaLast ? text.lastIndexOf(',') : text.lastIndexOf('.');
    const intPart = text.slice(0, decimalAt);
    if (!/^(\d+|\d{1,3}([.,]\d{3})+)$/.test(intPart)) {
      return fail(t('errors.thesisInput.priceNumber'));
    }
    normalized = commaLast
      ? text.replace(/\./g, '').replace(',', '.')
      : text.replace(/,/g, '');
  } else if (hasComma) {
    normalized = text.replace(',', '.');
    if (normalized.includes(',')) {
      return fail(t('errors.thesisInput.priceNumber'));
    }
  } else if (hasDot && /^\d{1,3}(\.\d{3})+$/.test(text)) {
    normalized = text.replace(/\./g, '');
  } else if (hasDot && (text.match(/\./g) ?? []).length > 1) {
    // Varios puntos sin ser miles regulares: «1.2.3» es malformado, no un
    // precio con decimales recortados (antes colaba como 1,20 €).
    return fail(t('errors.thesisInput.priceNumber'));
  } else {
    normalized = text;
  }
  const [whole, decimals = ''] = normalized.split('.');
  if (!/^\d+$/.test(whole) || !/^\d*$/.test(decimals)) {
    return fail(t('errors.thesisInput.priceNumber'));
  }
  if (decimals.length > 2) {
    return fail(t('errors.thesisInput.priceDecimals'));
  }
  const cents = Number(whole) * 100 + Number(decimals.padEnd(2, '0') || '0');
  if (!Number.isSafeInteger(cents) || cents <= 0) {
    return fail(t('errors.thesisInput.pricePositive'));
  }
  if (cents > MAX_THESIS_PRICE_CENTS) {
    return fail(t('errors.thesisInput.priceLimit'));
  }
  return ok(cents);
}

export type ThesisVisibility = 'private' | 'public' | 'paid';

/**
 * Visibilidad + precio como pareja: de pago exige precio; con
 * `strictPrice` (alta) un precio escrito para una tesis privada o
 * pública es un error claro en vez de perderse en silencio. Al
 * cambiar la visibilidad de una tesis ya de pago el precio viene
 * precargado, así que ahí se descarta sin bloquear el cambio.
 */
export function resolveVisibilityPrice(
  visibilityRaw: string,
  priceRaw: string,
  { strictPrice = false, locale = 'es' }: { strictPrice?: boolean; locale?: Locale } = {},
): InputResult<{ visibility: ThesisVisibility; priceCents: number | null }> {
  const t = createTranslator(locale);
  const visibility = visibilityRaw.trim().toLowerCase();
  if (visibility !== 'private' && visibility !== 'public' && visibility !== 'paid') {
    return fail(t('errors.thesisInput.visibility'));
  }
  const priceText = priceRaw.trim();
  if (visibility === 'paid') {
    if (!priceText) {
      return fail(t('errors.thesisInput.paidRequired'));
    }
    const price = parsePriceEurToCents(priceText, locale);
    return price.ok ? ok({ visibility, priceCents: price.value }) : price;
  }
  if (strictPrice && priceText) {
    return fail(t('errors.thesisInput.priceNotAllowed'));
  }
  return ok({ visibility, priceCents: null });
}

/** Ticker opcional: vacío = sin empresa; si viene, forma de ticker. */
export function normalizeCommunityTicker(raw: string, locale: Locale = 'es'): InputResult<string | null> {
  const t = createTranslator(locale);
  const symbol = raw.trim();
  if (!symbol) return ok(null);
  // A form value is not a URL segment. Validate the original text so
  // percent escapes and Unicode case folding can never pick another ticker.
  if (!/^[a-zA-Z0-9.^=-]+$/.test(symbol) || !looksLikeTicker(symbol)) {
    return fail(t('errors.thesisInput.tickerHint'));
  }
  return ok(symbol.toUpperCase());
}

export function validateThesisTitle(raw: string, locale: Locale = 'es'): InputResult<string> {
  const t = createTranslator(locale);
  const title = raw.trim();
  if (title.length < 2) return fail(t('errors.thesisInput.titleShort'));
  if (title.length > 400) return fail(t('errors.thesisInput.titleLong'));
  return ok(title);
}

export function validateThesisFile(
  file: { name: string; size: number } | null,
  missingMessage?: string,
  locale: Locale = 'es',
): InputResult<true> {
  const t = createTranslator(locale);
  if (!file || file.size === 0) return fail(missingMessage ?? t('errors.thesisInput.chooseFile'));
  const lower = file.name.toLowerCase();
  if (!THESIS_FILE_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
    return fail(t('errors.thesisInput.unsupportedFile'));
  }
  if (file.size > MAX_THESIS_FILE_BYTES) {
    const megabytes = (file.size / (1024 * 1024)).toFixed(1);
    const size = locale === 'es' ? megabytes.replace('.', ',') : megabytes;
    return fail(t('errors.thesisInput.fileSize', { size }));
  }
  return ok(true);
}
