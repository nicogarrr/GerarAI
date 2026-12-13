import { redirect } from 'next/navigation';

/**
 * /research/sources ya no es una pestaña (2026-12-13): duplicaba la vista
 * «Datos y fuentes» de la ficha de cada empresa (documentos, auditorías de
 * fuentes, subir archivo e importar URL ya viven allí, con más detalle).
 * Lo único que no estaba en la ficha —pegar texto manualmente— se integró
 * en su bloque «Añadir fuente». El inventario global entre empresas no era
 * un recorrido de usuario: era la misma lista sin contexto de empresa.
 *
 * La ruta queda solo como redirect seguro para marcadores y enlaces
 * viejos: con ticker válido aterriza en los documentos de esa ficha; sin
 * ticker (o con uno que no puede serlo) en el índice de empresas. Nunca
 * se construye una URL con texto sin validar del query.
 */
const TICKER_RE = /^[A-Z0-9.\-]{1,20}$/;

export default async function ResearchSourcesLegacyPage({
  searchParams,
}: {
  searchParams?: Promise<{ ticker?: string | string[] }>;
}) {
  const params = (await searchParams) ?? {};
  const raw = Array.isArray(params.ticker) ? params.ticker[0] : params.ticker;
  const ticker = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
  if (TICKER_RE.test(ticker)) {
    redirect(`/research/${encodeURIComponent(ticker)}?view=fuentes#documentos`);
  }
  redirect('/research');
}
