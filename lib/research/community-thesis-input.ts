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

export const MAX_THESIS_FILE_BYTES = 4 * 1024 * 1024;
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
export function parsePriceEurToCents(raw: string): InputResult<number> {
  const text = raw.trim().replace(/[€\s ]/g, '').replace(/^\+/, '');
  if (!text) return fail('Escribe el precio en euros, por ejemplo 9,00.');
  if (text.startsWith('-')) return fail('El precio debe ser mayor que cero.');
  if (!/^[0-9.,]+$/.test(text)) {
    return fail('El precio debe ser un número en euros, por ejemplo 9,00.');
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
      return fail('El precio debe ser un número en euros, por ejemplo 9,00.');
    }
    normalized = commaLast
      ? text.replace(/\./g, '').replace(',', '.')
      : text.replace(/,/g, '');
  } else if (hasComma) {
    normalized = text.replace(',', '.');
    if (normalized.includes(',')) {
      return fail('El precio debe ser un número en euros, por ejemplo 9,00.');
    }
  } else if (hasDot && /^\d{1,3}(\.\d{3})+$/.test(text)) {
    normalized = text.replace(/\./g, '');
  } else if (hasDot && (text.match(/\./g) ?? []).length > 1) {
    // Varios puntos sin ser miles regulares: «1.2.3» es malformado, no un
    // precio con decimales recortados (antes colaba como 1,20 €).
    return fail('El precio debe ser un número en euros, por ejemplo 9,00.');
  } else {
    normalized = text;
  }
  const [whole, decimals = ''] = normalized.split('.');
  if (!/^\d+$/.test(whole) || !/^\d*$/.test(decimals)) {
    return fail('El precio debe ser un número en euros, por ejemplo 9,00.');
  }
  if (decimals.length > 2) {
    return fail('El precio admite como máximo dos decimales, por ejemplo 9,50.');
  }
  const cents = Number(whole) * 100 + Number(decimals.padEnd(2, '0') || '0');
  if (!Number.isSafeInteger(cents) || cents <= 0) {
    return fail('El precio debe ser mayor que cero.');
  }
  if (cents > MAX_THESIS_PRICE_CENTS) {
    return fail('El precio supera el máximo permitido por ahora (1.000 €).');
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
  { strictPrice = false }: { strictPrice?: boolean } = {},
): InputResult<{ visibility: ThesisVisibility; priceCents: number | null }> {
  const visibility = visibilityRaw.trim().toLowerCase();
  if (visibility !== 'private' && visibility !== 'public' && visibility !== 'paid') {
    return fail('La visibilidad debe ser privada, pública o de pago.');
  }
  const priceText = priceRaw.trim();
  if (visibility === 'paid') {
    if (!priceText) {
      return fail('Una tesis de pago necesita un precio: escríbelo en euros, por ejemplo 9,00.');
    }
    const price = parsePriceEurToCents(priceText);
    return price.ok ? ok({ visibility, priceCents: price.value }) : price;
  }
  if (strictPrice && priceText) {
    return fail('El precio solo se aplica si eliges «De pago»; quítalo o cambia la visibilidad.');
  }
  return ok({ visibility, priceCents: null });
}

/** Ticker opcional: vacío = sin empresa; si viene, forma de ticker. */
export function normalizeCommunityTicker(raw: string): InputResult<string | null> {
  const ticker = raw.trim().toUpperCase();
  if (!ticker) return ok(null);
  if (!looksLikeTicker(ticker)) {
    return fail(
      `«${raw.trim()}» no parece un símbolo bursátil. Escribe el ticker, ` +
      'no el nombre de la empresa: por ejemplo AAPL o SAN.MC, o déjalo vacío.',
    );
  }
  return ok(ticker);
}

export function validateThesisTitle(raw: string): InputResult<string> {
  const title = raw.trim();
  if (title.length < 2) return fail('Escribe un título para tu tesis (al menos 2 caracteres).');
  if (title.length > 400) return fail('El título es demasiado largo (máximo 400 caracteres).');
  return ok(title);
}

export function validateThesisFile(
  file: { name: string; size: number } | null,
  missingMessage = 'Elige el archivo de tu tesis.',
): InputResult<true> {
  if (!file || file.size === 0) return fail(missingMessage);
  const lower = file.name.toLowerCase();
  if (!THESIS_FILE_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
    return fail(
      'Ese formato no se puede leer como tesis. Sube un PDF, DOCX, EPUB, ' +
      'TXT, Markdown, HTML, XLSX, CSV o una imagen (PNG, JPG o WebP).',
    );
  }
  if (file.size > MAX_THESIS_FILE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1).replace('.', ',');
    return fail(
      `El archivo pesa ${sizeMb} MB y el máximo es 4 MB. ` +
      'Comprime el PDF o sube una versión más ligera.',
    );
  }
  return ok(true);
}
