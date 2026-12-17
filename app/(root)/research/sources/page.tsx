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
const TICKER_RE = /^[A-Z0-9](?:[A-Z0-9.\-]{0,18}[A-Z0-9])?$/;

export default async function ResearchSourcesLegacyPage({
  searchParams,
}: {
  searchParams?: Promise<{ ticker?: string | string[] }>;
}) {
  const params = (await searchParams) ?? {};
  const raw = Array.isArray(params.ticker) ? params.ticker[0] : params.ticker;
  // «BRK/B» es la clase con barra: la ficha canónica usa punto (BRK.B).
  // Sin normalizar caía al índice; «..»/«.» pasaban el regex viejo y
  // construían /research/.. en vez de ir al índice.
  const ticker = typeof raw === 'string' ? raw.trim().toUpperCase().replace(/\//g, '.') : '';
  if (TICKER_RE.test(ticker)) {
    redirect(`/research/${encodeURIComponent(ticker)}?view=fuentes#documentos`);
  }
  redirect('/research');
}
