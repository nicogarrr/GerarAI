import { relayAsistentaLectura } from '@/lib/asistenta-lectura-relay';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/** Lectura de Asistenta: relay firmado al backend (flag apagado por defecto). */
export async function GET(request: Request) {
    return relayAsistentaLectura(request, '/api/asistenta/resumen');
}
