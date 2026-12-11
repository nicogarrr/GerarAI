'use client';

import { Download } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { downloadCsv } from '@/lib/export/download-csv';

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
