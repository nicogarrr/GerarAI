'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

const TABS = [
  { href: '/knowledge', key: 'nav.items.knowledge' },
  { href: '/inversores/aprender', key: 'investors.nav.learn' },
  // Grafo re-enlazado en A22: el recorrido con navegador real lo marcó
  // como fallo («grafo sin entrada visible») — la ruta existía solo por
  // URL directa desde la decisión A19. Es superficie única (no la
  // duplican paleta ni Biblioteca) y tiene límite de error propio hacia
  // Biblioteca si el dato real falla.
  { href: '/knowledge-graph', key: 'nav.items.grafo' },
  // Fuentes integrada en el hub de Biblioteca (orden Nicolas 2026-12-13):
  // /research/sources era una superficie suelta con solo flecha de vuelta;
  // ahora comparte barra con Biblioteca/Aprender/Grafo y la pagina la pinta.
  { href: '/research/sources', key: 'nav.items.fuentes' },
] as const;

/**
 * Hub único de aprendizaje: la biblioteca, las cartas/conceptos, el grafo y las fuentes
 * comparten esta barra. Antes el aprendizaje estaba partido entre
 * /knowledge y /discover/inversores; las rutas siguen válidas.
 */
export default function KnowledgeHubTabs() {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t('nav.items.knowledge')}
      className="scroll-affordance-x mb-5 flex snap-x flex-nowrap gap-2 overflow-x-auto border-b border-gray-800 pb-3"
    >
      {TABS.map((tab) => {
        const active = pathname === tab.href || pathname.startsWith(`${tab.href}/`);
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? 'page' : undefined}
            className={`inline-flex min-h-11 shrink-0 snap-start items-center rounded-lg px-3 py-1.5 text-sm transition-colors ${active ? 'bg-surface-2 font-medium text-gray-50 ring-1 ring-inset ring-gray-700/70' : 'text-gray-400 hover:bg-surface-2/60 hover:text-gray-100'}`}
          >
            {t(tab.key)}
          </Link>
        );
      })}
    </nav>
  );
}
