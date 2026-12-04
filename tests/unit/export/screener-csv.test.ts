import { describe, expect, it } from 'vitest';
import { csvOptionsFor, screenerCsvFilename, screenerRowsToCsv } from '@/lib/export/screener-csv';

const row = {
    symbol: 'AAPL',
    name: 'Apple Inc.',
    price: 150.25,
    currency: 'USD',
    priceDate: '2026-12-03',
    changePercent: -1.5,
    marketCap: 2_500_000_000_000,
    sector: 'Information Technology',
    exchange: 'NASDAQ',
    type: 'Stock' as const,
};

describe('screenerRowsToCsv', () => {
    it('es: delimitador ; y coma decimal, números crudos', () => {
        const lines = screenerRowsToCsv([row], 'es').split('\r\n');
        expect(lines[0]).toBe('Ticker;Nombre;Precio;Divisa;Fecha del precio;Variación %;Capitalización (USD);Sector;Bolsa;Tipo');
        expect(lines[1]).toBe('AAPL;Apple Inc.;150,25;USD;2026-12-03;-1,5;2500000000000;Information Technology;NASDAQ;Stock');
    });

    it('en: delimitador , y punto decimal', () => {
        const lines = screenerRowsToCsv([row], 'en').split('\r\n');
        expect(lines[0]).toBe('Ticker,Name,Price,Currency,Price date,Change %,Market cap (USD),Sector,Exchange,Type');
        expect(lines[1]).toBe('AAPL,Apple Inc.,150.25,USD,2026-12-03,-1.5,2500000000000,Information Technology,NASDAQ,Stock');
    });

    it('ausentes quedan vacíos: sin cap, sin variación, sin divisa ni fecha, precio 0', () => {
        const csv = screenerRowsToCsv(
            [{ ...row, price: 0, currency: null, priceDate: null, changePercent: null, marketCap: null }],
            'en',
        );
        expect(csv.split('\r\n')[1]).toBe('AAPL,Apple Inc.,,,,,,Information Technology,NASDAQ,Stock');
    });

    it('cap 0 o negativa es sin dato; una variación 0 real se conserva', () => {
        const csv = screenerRowsToCsv([{ ...row, marketCap: 0, changePercent: 0 }], 'en');
        expect(csv.split('\r\n')[1]).toBe('AAPL,Apple Inc.,150.25,USD,2026-12-03,0,,Information Technology,NASDAQ,Stock');
        const neg = screenerRowsToCsv([{ ...row, marketCap: -5 }], 'en');
        expect(neg.split('\r\n')[1].split(',')[6]).toBe('');
    });

    it('un nombre con coma o con = inicial va seguro', () => {
        const csv = screenerRowsToCsv([{ ...row, name: '=HYPERLINK("x"), Inc' }], 'en');
        expect(csv.split('\r\n')[1].startsWith('AAPL,"\'=HYPERLINK(""x""), Inc",')).toBe(true);
    });

    it('sin filas: solo cabecera', () => {
        expect(screenerRowsToCsv([], 'es').split('\r\n')).toHaveLength(2);
    });

    it('opciones por idioma', () => {
        expect(csvOptionsFor('es')).toEqual({ delimiter: ';', decimal: ',' });
        expect(csvOptionsFor('en')).toEqual({ delimiter: ',', decimal: '.' });
    });
});

describe('screenerCsvFilename', () => {
    it('slug del sector + fecha ISO', () => {
        expect(screenerCsvFilename('Information Technology', new Date('2026-12-04T10:00:00Z'))).toBe(
            'screener-information-technology-2026-12-04.csv',
        );
    });

    it('sector vacío o solo símbolos cae a «todos»', () => {
        expect(screenerCsvFilename('  ', new Date('2026-12-04T10:00:00Z'))).toBe('screener-todos-2026-12-04.csv');
        expect(screenerCsvFilename('///', new Date('2026-12-04T10:00:00Z'))).toBe('screener-todos-2026-12-04.csv');
    });
});
