import type { Locale } from '@/lib/i18n/locale';

/** Keep only the explicit public language choice, never the rest of the query. */
export function recoveryHref(path: '/sign-in' | '/forgot-password', locale?: Locale): string {
    return locale ? `${path}?lang=${locale}` : path;
}
