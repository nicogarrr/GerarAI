/**
 * i18n para server components y server actions.
 *
 * `getLocale()` lee la cookie `gerarai_locale` de la request (memoizada por
 * request con React `cache`, sin estado global mutable). `getT()` y
 * `getFormat()` devuelven las utilidades ligadas a ese locale:
 *
 *   const t = await getT();
 *   const fmt = await getFormat();
 *
 * Solo importable desde código de servidor: usa next/headers.
 */

import { cache } from 'react';
import { cookies, headers } from 'next/headers';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { createFormatters, type Formatters } from '../format.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { isLocale, LOCALE_COOKIE, negotiateLocale, type Locale } from './locale.ts';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { requiresSession } from '@/lib/auth/session-gate';
import { isFixedEnglishPath } from '@/lib/public/fixed-english';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { createTranslator, type TranslateFn } from './translate.ts';

/**
 * Locale de la request actual: cookie `gerarai_locale` si existe; si no,
 * negociacion con `Accept-Language`; por defecto `es`.
 */
// Rutas de idioma fijo inglés: `<html lang>` y el shell concuerdan con su
// cuerpo aunque el visitante traiga la cookie en español (PAS-13/UI-08).
export const getLocale = cache(async (): Promise<Locale> => {
  const requestHeaders = await headers();
  const requested = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
  const [pathname, search = ''] = requested.split('?');
  if (isFixedEnglishPath(pathname)) return 'en';
  // Continuidad de idioma por navegación pública (QA 2026-12-16): los
  // enlaces del lado inglés (/en, /demo) llevan `?lang=en` y las páginas
  // públicas neutras concuerdan SIN escribir ni pisar la cookie; la
  // preferencia duradera solo la fija una acción explícita (selector ES/EN
  // o Ajustes → Idioma). El parámetro manda sobre la cookie en esa
  // petición y no aplica a rutas autenticadas.
  if (!requiresSession(pathname)) {
    const lang = new URLSearchParams(search).get('lang');
    if (isLocale(lang)) return lang;
  }
  const store = await cookies();
  const cookieValue = store.get(LOCALE_COOKIE)?.value;
  if (cookieValue) return negotiateLocale(cookieValue, null);
  return negotiateLocale(null, requestHeaders.get('accept-language'));
});

/** t() ligada al locale de la request. */
export async function getT(): Promise<TranslateFn> {
  return createTranslator(await getLocale());
}

/** Funciones de formato (números, fechas, importes) ligadas al locale. */
export async function getFormat(): Promise<Formatters> {
  return createFormatters(await getLocale());
}
