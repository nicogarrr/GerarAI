/** Meses del calendario IPO: IDs YYYY-MM del conector o nombres ES heredados. */
import type { Locale } from '@/lib/i18n/locale';

const monthName = (index: number, locale: Locale): string =>
    new Intl.DateTimeFormat(locale, { month: 'long' }).format(new Date(2024, index, 1));

const ES_MONTH_INDEX: Record<string, number> = Object.fromEntries(
    Array.from({ length: 12 }, (_, index) => [monthName(index, 'es'), index]),
);

const ISO_MONTH = /^(?!0000)[0-9]{4}-(?:0[1-9]|1[0-2])$/;

/** Localiza el mes y su año sin cambiar el periodo según el huso del servidor. */
export function ipoMonthsLabel(months: string[], locale: Locale): string {
    const datedMonth = new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric', timeZone: 'UTC' });
    return months.map((value) => {
        if (ISO_MONTH.test(value)) return datedMonth.format(new Date(`${value}-01T00:00:00Z`));
        if (locale !== 'en') return value;
        const index = ES_MONTH_INDEX[value.toLowerCase()];
        return index === undefined ? value : monthName(index, 'en');
    }).join(', ');
}
