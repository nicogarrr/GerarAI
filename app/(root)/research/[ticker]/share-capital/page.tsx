import { redirect } from 'next/navigation';

/**
 * Dilución y recompras es ahora una sección de la pestaña Valoración y
 * finanzas de la ficha (auditoría 5, 11-dic-2026; antes Finanzas). La URL
 * histórica se conserva con redirect a la sección.
 */
export default async function ShareCapitalRedirect({ params }: { params: Promise<{ ticker: string }> }) {
  const ticker = (await params).ticker.toUpperCase();
  redirect(`/research/${encodeURIComponent(ticker)}?view=valoracion#dilucion`);
}
