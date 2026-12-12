/**
 * Locales soportados y la cookie que fija el idioma de la interfaz.
 *
 * Módulo puro (sin React ni next/headers): se importa igual desde server,
 * client y scripts. El selector de idioma está en Ajustes y escribe la
 * cookie `gerarai_locale`; no hay prefijos de URL por idioma.
 */

export const SUPPORTED_LOCALES = ['es', 'en'] as const;

export type Locale = (typeof SUPPORTED_LOCALES)[number];

/** Idioma por defecto cuando no hay cookie o su valor no es válido. */
export const DEFAULT_LOCALE: Locale = 'es';

/** Cookie de preferencia de idioma (la lee el servidor en cada request). */
export const LOCALE_COOKIE = 'gerarai_locale';

/** Locale Intl que corresponde a cada idioma de la app. */
const INTL_LOCALES: Record<Locale, string> = { es: 'es-ES', en: 'en-US' };

export function isLocale(value: unknown): value is Locale {
  return typeof value === 'string' && (SUPPORTED_LOCALES as readonly string[]).includes(value);
}

/**
 * Normaliza un valor de cookie a un Locale soportado. Acepta la forma larga
 * de navegador («es-ES», «en-US») por si la cookie se escribe a mano.
 */
export function parseLocale(value: string | null | undefined): Locale {
  if (!value) return DEFAULT_LOCALE;
  const short = value.trim().toLowerCase().split('-')[0];
  return isLocale(short) ? short : DEFAULT_LOCALE;
}

/**
 * Locale inicial de una peticion: la cookie de Ajustes manda siempre; sin
 * cookie valida se negocia con `Accept-Language` (primera visita de un
 * navegador en ingles entra en ingles en vez de en espanol); sin nada
 * soportado, espanol. Respeta los pesos q y descarta q=0 («no quiero este
 * idioma»). No escribe cookie: la eleccion explicita sigue siendo del
 * selector, y cambiar el idioma del navegador sigue surtiendo efecto hasta
 * que el usuario elige en Ajustes.
 */
export function negotiateLocale(
  cookieValue: string | null | undefined,
  acceptLanguage: string | null | undefined,
): Locale {
  if (cookieValue) {
    const short = cookieValue.trim().toLowerCase().split('-')[0];
    if (isLocale(short)) return short;
  }
  if (!acceptLanguage) return DEFAULT_LOCALE;
  const candidates = acceptLanguage
    .split(',')
    .map((part, index) => {
      const [tag, ...params] = part.trim().split(';');
      const qParam = params.map((param) => param.trim()).find((param) => param.startsWith('q='));
      const q = qParam ? Number(qParam.slice(2)) : 1;
      return { short: (tag ?? '').trim().toLowerCase().split('-')[0], q: Number.isFinite(q) ? q : 0, index };
    })
    .filter((candidate): candidate is { short: Locale; q: number; index: number } => candidate.q > 0 && isLocale(candidate.short))
    .sort((a, b) => b.q - a.q || a.index - b.index);
  return candidates[0]?.short ?? DEFAULT_LOCALE;
}

/**
 * Idioma de la página ya pintada (el layout pone `<html lang>` con la cookie de
 * Ajustes → Idioma). Para código de cliente sin hooks (toasts); en el servidor
 * o sin documento, español.
 */
export function documentLocale(): Locale {
  if (typeof document === 'undefined') return DEFAULT_LOCALE;
  return parseLocale(document.documentElement.lang);
}

/** Locale Intl («es-ES» / «en-US») para Intl.NumberFormat y DateTimeFormat. */
export function intlLocale(locale: Locale): string {
  return INTL_LOCALES[locale];
}
