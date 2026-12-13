import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

/**
 * Hub de riesgo de cartera. La vista de entrada es Exposiciones y X-Ray; las
 * otras tres (rendimiento, estrés y what-if) son hijos de Cartera en el
 * menú lateral. La ruta queda como URL estable del hub.
 */
export default function PortfolioRiskPage() {
  redirect('/risk');
}
