import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import { toCsvTable } from '@/lib/export/download-csv';

// TradingView Essential incluye importar/exportar la watchlist y GerarAI no
// tenía ninguna exportación de Seguimiento (matriz 15-dic-2026). Alcance
// exacto: SOLO exportación de solo lectura de la columna symbol de las filas
// ya cargadas; la importación queda aparcada (otro carril) y la fecha de
// alta no se exporta (la copia en caché puede no ser la fecha real y un
// valor inválido rompería el render de la página).
describe('exportación CSV de Seguimiento', () => {
    const source = readFileSync(path.join(process.cwd(), 'app/(root)/watchlist/page.tsx'), 'utf8');
    const csvSection = source.slice(source.indexOf('const watchlistCsv'), source.indexOf('const watchlistCsv') + 600);

    it('exporta solo la columna symbol de la lista seguida completa', () => {
        expect(csvSection).toContain("['symbol']");
        expect(csvSection).toContain('watchlistItems.map((item) => [item.symbol])');
        // Ni la página visible ni las filas enriquecidas ni la fecha de alta.
        expect(csvSection).not.toContain('pageItems');
        expect(csvSection).not.toContain('watchlistStocks');
        expect(csvSection).not.toContain('addedAt');
    });

    it('no añade lecturas nuevas: la exportación usa solo el estado ya cargado', () => {
        expect(csvSection).not.toContain('await');
        expect(csvSection).not.toContain('getWatchlist');
    });

    it('solo con estado actual y vigente (ni copia guardada ni stale), con alcance visible', () => {
        expect(source).toContain('!unavailable && !stateStale && watchlistItems.length > 0');
        // La etiqueta declara el total seguido con claves EXISTENTES
        // («Exportar CSV · 12 instrumentos»), sin claves i18n nuevas.
        expect(source).toContain("t('screener.screens.exportCsv')");
        expect(source).toContain("t('watchlist.page.overview.instrumentsMany', { count: watchlistItems.length })");
        expect(source).toContain("t('watchlist.page.overview.instrumentsOne')");
    });

    it('round-trip: símbolos con cualificador de mercado vuelven intactos', () => {
        const csv = toCsvTable(['symbol'], [['SAN.MC'], ['BRK.B'], ['AAPL']]);
        const rows = csv.trim().split('\r\n');
        expect(rows[0]).toBe('symbol');
        expect(rows.slice(1)).toEqual(['SAN.MC', 'BRK.B', 'AAPL']);
    });

    it('seguridad anti fórmula de hoja de cálculo (compartida)', () => {
        const csv = toCsvTable(['symbol'], [['=CMD()']]);
        expect(csv).toContain(`'=CMD()`);
    });
});
