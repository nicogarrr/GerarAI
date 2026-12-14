import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextResponse } from 'next/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { proxyZipDownload } from '@/lib/research/zip-proxy';

type RouteContext = { params: Promise<{ ticker: string; versionId: string }> };

/** Proxy privado del paquete verificable de UNA versión publicada: la firma
 *  Research OS nunca llega al navegador y el backend acota por tenant, así
 *  que otro usuario recibe 404 igual que si la versión no existiera. */
async function getHandler(_request: Request, { params }: RouteContext) {
  await requireAuthenticatedUser();
  const { ticker, versionId } = await params;
  const clean = ticker.trim().toUpperCase();
  if (!/^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(clean) || !/^[1-9]\d*$/.test(versionId)) {
    return NextResponse.json({ detail: 'Versión no válida' }, { status: 400 });
  }
  return proxyZipDownload({
    path: `/api/thesis/${encodeURIComponent(clean)}/versions/${versionId}/package.zip`,
    filename: `gerarai-tesis-${clean}-paquete.zip`,
    exportErrorDetail: 'No se pudo descargar el paquete de la versión',
    notFoundDetail: 'No hay una versión publicada con ese identificador',
  });
}

export const GET = withAuthErrors(getHandler);
