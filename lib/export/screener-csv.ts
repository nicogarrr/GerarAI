/**
 * CSV del screener: las mismas filas que ve el usuario, con datos crudos
 * (sin formato de miles) y celdas vacías donde la fuente no da el dato.
 */
import { toCsv, type CsvOptions } from './csv';
import type { RealScreenerRow } from '@/lib/actions/screener.actions';

export type ScreenerCsvLocale = 'es' | 'en';

const HEADERS: Record<ScreenerCsvLocale, string[]> = {
    es: ['Ticker', 'Nombre', 'Precio', 'Divisa', 'Fecha del precio', 'Variación %', 'Capitalización (USD)', 'Sector', 'Bolsa', 'Tipo'],
    en: ['Ticker', 'Name', 'Price', 'Currency', 'Price date', 'Change %', 'Market cap (USD)', 'Sector', 'Exchange', 'Type'],
};

/** Excel en español espera «;» y coma decimal; en inglés, «,» y punto. */
export function csvOptionsFor(locale: ScreenerCsvLocale): CsvOptions {
    return locale === 'es' ? { delimiter: ';', decimal: ',' } : { delimiter: ',', decimal: '.' };
}

type ScreenerCsvRow = Pick<
    RealScreenerRow,
    'symbol' | 'name' | 'price' | 'currency' | 'priceDate' | 'changePercent' | 'marketCap' | 'sector' | 'exchange' | 'type'
>;

export function screenerRowsToCsv(rows: readonly ScreenerCsvRow[], locale: ScreenerCsvLocale = 'es'): string {
    const body = rows.map((r) => [
        r.symbol,
        r.name,
        // Como en pantalla: un precio no positivo es «sin dato», no un 0.
        typeof r.price === 'number' && r.price > 0 ? r.price : null,
        r.currency ?? null,
        r.priceDate ?? null,
        r.changePercent ?? null,
        typeof r.marketCap === 'number' && r.marketCap > 0 ? r.marketCap : null,
        r.sector,
        r.exchange,
        r.type,
    ]);
    return toCsv(HEADERS[locale], body, csvOptionsFor(locale));
}

export function screenerCsvFilename(sector: string, today: Date = new Date()): string {
    const slug = sector.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'todos';
    return `screener-${slug}-${today.toISOString().slice(0, 10)}.csv`;
}
