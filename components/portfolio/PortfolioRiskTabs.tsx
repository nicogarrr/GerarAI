'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

const TABS = [
  { href: '/risk', key: 'portfolio.riskTabs.exposures' },
  { href: '/portfolio/intelligence', key: 'portfolio.riskTabs.performance' },
  { href: '/portfolio/stress', key: 'portfolio.riskTabs.stress' },
  { href: '/portfolio/what-if', key: 'portfolio.riskTabs.whatIf' },
] as const;

/**
 * Barra única del riesgo de cartera: exposiciones, rendimiento/correlación,
 * estrés histórico y simulador what-if. Las cuatro rutas siguen siendo
 * válidas; /portfolio/riesgo redirige a la primera y esta barra mantiene la
 * navegación entre ellas sin el laberinto de 5 sitios anterior.
 */
export default function PortfolioRiskTabs() {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t('portfolio.riskTabs.aria')}
      className="mb-5 flex flex-nowrap gap-2 overflow-x-auto border-b border-gray-800 pb-3 [-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {TABS.map((tab) => {
        const active = pathname === tab.href || pathname.startsWith(`${tab.href}/`);
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? 'page' : undefined}
            className={`inline-flex min-h-11 shrink-0 items-center rounded-lg px-3 py-1.5 text-sm transition-colors ${active ? 'bg-surface-2 font-medium text-gray-50 ring-1 ring-inset ring-gray-700/70' : 'text-gray-400 hover:bg-surface-2/60 hover:text-gray-100'}`}
          >
            {t(tab.key)}
          </Link>
        );
      })}
    </nav>
  );
}
