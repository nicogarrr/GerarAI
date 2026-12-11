import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

/**
 * /dca no era una ruta (404, auditoría 7): la DCA vive como subvista de
 * /propicks («Oportunidades DCA»). Esta página es solo un redirect estable
 * a esa vista, mismo patrón que /portfolio/riesgo → /risk: así /dca existe,
 * el catálogo la enlaza con un href limpio y el buscador la encuentra.
 */
export default function DcaPage() {
  redirect('/propicks?tab=oportunidades');
}
