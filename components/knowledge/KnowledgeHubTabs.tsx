'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

const TABS = [
  { href: '/knowledge', key: 'nav.items.knowledge' },
  { href: '/inversores/aprender', key: 'investors.nav.learn' },
  // Sin Grafo (decisión A19, con evidencia en el informe ux-ui de A19):
  // /knowledge-graph rompía de forma determinista en A12 (referencia
  // 1174495047) y nadie lo ha reverificado con sesión en producción; sus
  // tests locales pasan (69/69) pero eso no prueba el dato real. No se
  // re-enlaza a ciegas ni se retira (superficie completa y única: no la
  // duplican paleta ni Biblioteca). Vuelve aquí, como pestaña del hub,
  // tras la checklist con sesión; mientras, la ruta existe por URL
  // directa con límite de error propio hacia Biblioteca.
  { href: '/inversores/canales', key: 'nav.items.canales' },
] as const;

/**
 * Hub único de aprendizaje: la biblioteca, las cartas/conceptos, el grafo y
 * los canales comparten esta barra. Antes el aprendizaje estaba partido entre
 * /knowledge y /discover/inversores; las rutas siguen válidas.
 */
export default function KnowledgeHubTabs() {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t('nav.items.knowledge')}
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
