'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

const TABS = [
  { href: '/mercados', key: 'nav.items.panoramaMercado' },
  { href: '/temas', key: 'nav.items.temas' },
  { href: '/cuellos', key: 'nav.items.cuellos' },
] as const;

/**
 * Hub de mercados: Panorama, Temas y Cuellos de botella dejan de ser tres
 * destinos separados en Descubrir y comparten esta barra. Las rutas siguen
 * siendo válidas para enlaces directos.
 */
export default function MarketsHubTabs() {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t('nav.items.panoramaMercado')}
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
