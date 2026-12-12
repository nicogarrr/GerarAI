// CSV del cliente (screener/backtest): una celda de texto que empieza por
// = + - @ la ejecutan Excel/Sheets como fórmula. Escape con apóstrofo,
// mismo criterio que el backend (csv_safe.py); los números no se tocan.
import { describe, expect, it } from 'vitest';

import { toCsvRow, toCsvTable } from '@/lib/export/download-csv';

describe('toCsvRow anti formula-injection', () => {
    it('escapa celdas de texto peligrosas', () => {
        expect(toCsvRow(['=2+5', '+cmd', '@SUM(A1)', '  =2+5', '\t=2+5'])).toBe(
            "'=2+5,'+cmd,'@SUM(A1),'  =2+5,'\t=2+5",
        );
    });

    it('no toca números ni texto normal', () => {
        expect(toCsvRow(['ACME', -1.5, 0, 'San José'])).toBe('ACME,-1.5,0,San José');
        expect(toCsvTable(['ticker'], [['=ACME']])).toBe("ticker\r\n'=ACME\r\n");
    });
});
