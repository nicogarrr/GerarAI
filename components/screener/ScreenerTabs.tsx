'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';
import { scrollToHashAnchor } from '@/lib/search/scroll-to-hash';

export type ScreenerTabKey = 'explorar' | 'filtros' | 'fosos' | 'backtest';

const TABS = [
  { href: '/screener', key: 'explorar', labelKey: 'screener.tabs.explore' },
  { href: '/screener?tab=filtros#filtros-guardados', key: 'filtros', labelKey: 'screener.tabs.saved' },
  { href: '/screener/fosos', key: 'fosos', labelKey: 'screener.tabs.moat' },
  { href: '/screener/backtest', key: 'backtest', labelKey: 'screener.tabs.backtest' },
] as const;

/**
 * Barra única del screener: Explorar (panorama), Mis filtros (constructor y
 * guardados) y Ranking de fosos (la vista huérfana del motor de moat). Las
 * tres rutas siguen siendo válidas; la barra las presenta como un solo
 * producto y marca la activa también en subrutas de filtros guardados.
 *
 * `active` permite corregir la pestaña cuando la ruta no dice lo que el
 * usuario está haciendo: ejecutar un filtro de un clic con la query en
 * /screener es explorar, no gestionar filtros guardados, así que esa vista
 * pasa active="explorar" mientras hay un filtro en la URL. Sin prop, la
 * activa se deduce de la ruta, como antes. La ruta /screeners redirige a
 * /screener?tab=filtros; solo su detalle /screeners/[id] sigue existiendo
 * como ruta propia y deduce «filtros».
 */
export default function ScreenerTabs({ active }: { active?: ScreenerTabKey }) {
  const pathname = usePathname();
  const t = useT();
  const deduced: ScreenerTabKey =
    pathname === '/screeners' || pathname.startsWith('/screeners/')
      ? 'filtros'
      : pathname === '/screener/fosos' || pathname.startsWith('/screener/fosos/')
        ? 'fosos'
        : pathname === '/screener/backtest' || pathname.startsWith('/screener/backtest/')
          ? 'backtest'
          : 'explorar';
  const activeKey = active ?? deduced;
  return (
    <nav
      aria-label={t('screener.tabs.aria')}
      className="mb-5 flex flex-wrap gap-2 border-b border-gray-800 pb-3"
    >
      {TABS.map((tab) => {
        const isActive = tab.key === activeKey;
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={isActive ? 'page' : undefined}
            onClick={tab.key === 'filtros' ? (event) => {
              if (!event.defaultPrevented && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                scrollToHashAnchor('filtros-guardados', { intervalMs: 150, maxAttempts: 80 });
              }
            } : undefined}
            className={`inline-flex min-h-11 shrink-0 items-center rounded-lg px-3 py-1.5 text-sm transition-colors ${isActive ? 'bg-surface-2 font-medium text-gray-50 ring-1 ring-inset ring-gray-700/70' : 'text-gray-400 hover:bg-surface-2/60 hover:text-gray-100'}`}
          >
            {t(tab.labelKey)}
          </Link>
        );
      })}
    </nav>
  );
}
