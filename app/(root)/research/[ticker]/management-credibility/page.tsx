import { redirect } from 'next/navigation';

/**
 * La credibilidad de la directiva es ahora una sección de la pestaña Datos
 * y fuentes de la ficha (auditoría 5, 11-dic-2026; antes Seguimiento). La URL
 * histórica se conserva con redirect a la sección.
 */
export default async function ManagementCredibilityRedirect({ params }: { params: Promise<{ ticker: string }> }) {
  const ticker = (await params).ticker.toUpperCase();
  redirect(`/research/${encodeURIComponent(ticker)}?view=fuentes#directiva`);
}
