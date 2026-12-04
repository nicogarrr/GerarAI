'use client';

import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { downloadBlob } from '@/lib/download-blob';
import { CSV_BOM } from '@/lib/export/csv';
import { screenerCsvFilename, screenerRowsToCsv, type ScreenerCsvLocale } from '@/lib/export/screener-csv';
import type { RealScreenerRow } from '@/lib/actions/screener.actions';

/** Descarga las filas visibles del screener como CSV (se genera en el navegador:
 *  sin petición extra ni cuota). Datos ausentes = celda vacía. */
export default function ScreenerCsvButton({
    rows,
    sector,
    locale,
}: {
    rows: RealScreenerRow[];
    sector: string;
    locale: ScreenerCsvLocale;
}) {
    const label = locale === 'en' ? 'Export CSV' : 'Exportar CSV';
    return (
        <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={rows.length === 0}
            onClick={() => {
                const csv = screenerRowsToCsv(rows, locale);
                downloadBlob(screenerCsvFilename(sector), new Blob([CSV_BOM, csv], { type: 'text/csv;charset=utf-8' }));
            }}
        >
            <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {label}
        </Button>
    );
}
