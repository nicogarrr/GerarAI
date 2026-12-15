import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextResponse } from 'next/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { proxyZipDownload } from '@/lib/research/zip-proxy';

type RouteContext = { params: Promise<{ id: string }> };

/** Original privado de un documento subido a la Biblioteca: proxy firmado,
 *  el backend solo lo sirve al tenant dueño (404 para cualquier otro). */
async function getHandler(_request: Request, { params }: RouteContext) {
  await requireAuthenticatedUser();
  const { id } = await params;
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ detail: 'Documento inválido' }, { status: 400 });
  }
  return proxyZipDownload({
    path: `/api/knowledge/documents/${id}/download`,
    filename: `documento-${id}`,
    exportErrorDetail: 'No se pudo descargar el documento',
    notFoundDetail: 'Documento no encontrado',
    preserveUpstreamFile: true,
    maxBytes: 15 * 1024 * 1024,
  });
}

export const GET = withAuthErrors(getHandler);
