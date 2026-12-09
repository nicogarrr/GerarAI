import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

/**
 * /recomendaciones quedó huérfana: el veredicto y el "por qué" viven en la
 * ficha (ThesisDecisionCard + panel de defensibilidad) y esta pantalla usaba
 * un motor antiguo que ya no alimenta la decisión publicada. Se retira del
 * producto y redirige a Research; no se borra el histórico de la ruta.
 */
export default function RecomendacionesPage() {
  redirect('/research');
}
