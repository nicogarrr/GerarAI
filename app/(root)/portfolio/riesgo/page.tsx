import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

/**
 * Hub de riesgo de cartera. La vista de entrada es Exposiciones y X-Ray; las
 * otras tres (rendimiento, estrés y what-if) se alcanzan con la barra común
 * PortfolioRiskTabs en todas ellas. La ruta queda como URL estable del hub.
 */
export default function PortfolioRiskPage() {
  redirect('/risk');
}
