import { redirect } from 'next/navigation';

// /politicos era una página aparte (#4756): la lista vive ahora como pestaña
// Políticos de /insider (?vista=politicos). Se conserva esta ruta solo como
// redirect para los enlaces viejos, con los mismos filtros.
const KEPT = ['camara', 'partido', 'orden', 'q', 'n', 'pagina'] as const;

export default async function PoliticiansRedirect({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const params = new URLSearchParams();
  for (const key of KEPT) {
    const value = sp[key];
    if (typeof value === 'string' && value) params.set(key, value);
  }
  params.set('vista', 'politicos');
  redirect(`/insider?${params.toString()}#politicos`);
}
