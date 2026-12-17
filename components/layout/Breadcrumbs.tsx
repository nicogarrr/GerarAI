'use client';

import IntentLink from '@/components/layout/IntentLink';
import { usePathname } from 'next/navigation';
import { ChevronRight } from 'lucide-react';
import { buildCrumbs } from '@/lib/nav/build-crumbs';
import { useT } from '@/lib/i18n/client';

/**
 * Migas: la jerarquia se calcula en `lib/nav/build-crumbs.ts` (funcion pura
 * testeable, una sola fuente: ROUTE_CATALOG). La ultima miga NO se pinta:
 * es la pagina actual y su nombre ya es el H1 justo debajo (y el item
 * activo del menu lateral); repetirlo era el titulo duplicado de cada
 * pantalla (queja de Nicolás, 2026-12-13). Las migas quedan como lo que
 * aportan: los niveles padre, navegables. Si solo quedaria «Inicio», la
 * fila entera sobra y no se pinta.
 */
export default function Breadcrumbs() {
  const pathname = usePathname();
  const t = useT();
  // En la ficha de empresa no hay migas: una sola fila de seis pestañas es
  // toda la navegación (opción 1, 29-oct-2026; el nivel «Análisis» fantasma
  // desaparece). Las subrutas de la ficha (news, sources, assistant) las
  // conservan porque son páginas aparte.
  const fichaMatch = /^\/research\/([^/]+)\/?$/.exec(pathname);
  if (fichaMatch && !['news', 'sources', 'assistant'].includes(fichaMatch[1])) return null;
  const crumbs = buildCrumbs(pathname).slice(0, -1);
  if (crumbs.length < 2) return null;

  return (
    <nav aria-label={t('shell.breadcrumbs.aria')} className="mb-4 hidden md:block">
      <ol className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-muted-foreground">
        {crumbs.map((crumb, index) => {
          const text = crumb.labelKey ? t(crumb.labelKey) : crumb.rawLabel;
          return (
            <li className="flex items-center gap-1.5" key={`${text}-${index}`}>
              {index > 0 && <ChevronRight aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
              {crumb.href ? (
                <IntentLink href={crumb.href} className="inline-flex min-w-0 max-w-[24ch] items-center transition-colors hover:text-accent-ink"><span className="truncate">{text}</span></IntentLink>
              ) : (
                <span className="max-w-[24ch] truncate">{text}</span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
