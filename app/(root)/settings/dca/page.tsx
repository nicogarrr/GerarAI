import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

/**
 * /settings/dca no era una ruta (404, A12 en vivo): los avisos DCA viven en
 * /settings/dca-alertas. Esta página es solo un redirect estable a esa
 * vista, mismo patrón que /dca → /propicks?tab=oportunidades: así
 * /settings/dca existe y la URL que un usuario adivina no cae en
 * «Página no encontrada».
 */
export default function SettingsDcaPage() {
  redirect('/settings/dca-alertas');
}
