'use client';

import { Download } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { downloadCsv, toCsvTable } from '@/lib/export/download-csv';
import { buildTablePdf, buildXlsx, downloadBytes, type ExportRow } from '@/lib/export/table-export';

type ExportCsvButtonProps = {
    /** CSV ya construido (todas las filas, no solo la pagina visible). */
    csv: string;
    /** Nombre del fichero descargado. */
    filename: string;
    /** Etiqueta del boton (ya traducida). */
    label: string;
};

/** Boton «Exportar CSV» para resultados ya cargados en el cliente. */
export default function ExportCsvButton({ csv, filename, label }: ExportCsvButtonProps) {
    return (
        <Button type="button" variant="outline" size="sm" className="min-h-[44px] gap-2" onClick={() => downloadCsv(csv, filename)}>
            <Download aria-hidden="true" className="h-4 w-4" />
            {label}
        </Button>
    );
}

type ExportTableButtonsProps = {
    /** Título de la tabla (cabecera del PDF). */
    title: string;
    headers: string[];
    /** Todas las filas, no solo la página visible. */
    rows: ExportRow[];
    /** Nombre base sin extensión. */
    filename: string;
    labels: { csv: string; excel: string; pdf: string };
};

/** «Exportar CSV / Excel / PDF» de la misma tabla ya cargada en pantalla. */
export function ExportTableButtons({ title, headers, rows, filename, labels }: ExportTableButtonsProps) {
    if (rows.length === 0) return null;
    const base = filename.replace(/\.(csv|xlsx|pdf)$/i, '');
    return (
        <span className="inline-flex flex-wrap gap-2">
            <ExportCsvButton csv={toCsvTable(headers, rows)} filename={`${base}.csv`} label={labels.csv} />
            <Button
                type="button"
                variant="outline"
                size="sm"
                className="min-h-[44px] gap-2"
                onClick={() => downloadBytes(
                    buildXlsx(headers, rows),
                    `${base}.xlsx`,
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                )}
            >
                <Download aria-hidden="true" className="h-4 w-4" />
                {labels.excel}
            </Button>
            <Button
                type="button"
                variant="outline"
                size="sm"
                className="min-h-[44px] gap-2"
                onClick={() => downloadBytes(buildTablePdf(title, headers, rows), `${base}.pdf`, 'application/pdf')}
            >
                <Download aria-hidden="true" className="h-4 w-4" />
                {labels.pdf}
            </Button>
        </span>
    );
}
