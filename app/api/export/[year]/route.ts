import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextResponse } from 'next/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { proxyZipDownload } from '@/lib/research/zip-proxy';

type RouteContext = { params: Promise<{ year: string }> };

/**
 * Proxy binario de la exportación anual en hoja de cálculo (XLSX o ZIP de
 * CSV es-ES): la firma Research OS nunca llega al navegador. Año y formato
 * en lista blanca; la ruta del backend se construye solo desde literales
 * validados (sin SSRF). Límite de 25 MB, el mismo que declara el backend
 * (data-engine/app/services/spreadsheet_export.py MAX_EXPORT_BYTES): por
 * encima, 413 explícito sin descarga parcial.
 */
const MAX_EXPORT_BYTES = 25 * 1024 * 1024;

async function getHandler(request: Request, { params }: RouteContext) {
    await requireAuthenticatedUser();
    const { year: rawYear } = await params;
    const year = Number(rawYear);
    if (!/^\d{4}$/.test(rawYear) || year < 2000 || year > 2100) {
        return NextResponse.json({ detail: 'Año de exportación inválido' }, { status: 400 });
    }
    const format = new URL(request.url).searchParams.get('format');
    if (format !== 'xlsx' && format !== 'zip') {
        return NextResponse.json({ detail: 'Formato de exportación inválido' }, { status: 400 });
    }
    return proxyZipDownload({
        path: `/api/export/${year}?format=${format}`,
        filename: `gerarai-export-${year}.${format}`,
        exportErrorDetail: 'No se pudo exportar la hoja de cálculo',
        contentType: format === 'xlsx'
            ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            : 'application/zip',
        maxBytes: MAX_EXPORT_BYTES,
    });
}

export const GET = withAuthErrors(getHandler);
