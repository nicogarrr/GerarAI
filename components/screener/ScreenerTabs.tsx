'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

const TABS = [
  { href: '/screener', key: 'screener.tabs.explore' },
  { href: '/screeners', key: 'screener.tabs.saved' },
  { href: '/research/moat-ranking', key: 'screener.tabs.moat' },
] as const;

/**
 * Barra única del screener: Explorar (panorama), Mis filtros (constructor y
 * guardados) y Ranking de fosos (la vista huérfana del motor de moat). Las
 * tres rutas siguen siendo válidas; la barra las presenta como un solo
 * producto y marca la activa también en subrutas de filtros guardados.
 */
export default function ScreenerTabs() {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t('screener.tabs.aria')}
      className="mb-5 flex flex-nowrap gap-2 overflow-x-auto border-b border-gray-800 pb-3 [-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {TABS.map((tab) => {
        const active = tab.href === '/screeners'
          ? pathname === '/screeners' || pathname.startsWith('/screeners/')
          : pathname === tab.href || pathname.startsWith(`${tab.href}/`);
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
