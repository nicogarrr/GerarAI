'use client';

import { useState, type ReactNode } from 'react';

import { useT } from '@/lib/i18n/client';

/**
 * Envoltorio cliente del «Ver más» de noticias en la ficha de empresa.
 *
 * Renderiza la misma <section> que NewsEventsFlow pintaba en servidor y añade
 * el corte inicial: colapsado, las filas a partir de la 4.ª (móvil) o 6.ª
 * (desktop) quedan display:none pero SIGUEN en el DOM, así que los anclajes
 * de la ficha y la búsqueda en página no se rompen. El botón las muestra sin
 * recargar; la paginación por ?pagina del flujo no cambia.
 *
 * Los n+4 / n+6 de las clases son LITERALES para que Tailwind los genere (no
 * puede evaluar constantes interpoladas); equivalen a
 * FICHA_NEWS_SHOW_MORE_MOBILE+1 y FICHA_NEWS_SHOW_MORE_DESKTOP+1 de
 * lib/ficha-news-display.ts y los fijan los tests.
 */
export function FichaNewsShowMore({ children, hasHidden }: { children: ReactNode; hasHidden: boolean }) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  return (
    <section
      className={`rounded-lg border border-gray-800 bg-surface-1 p-5${
        expanded
          ? ''
          : ' [&>div>table>tbody>tr:nth-of-type(n+4)]:hidden md:[&>div>table>tbody>tr:nth-of-type(n+6)]:hidden'
      }`}
      data-expanded={expanded}
    >
      {children}
      {hasHidden ? (
        <button
          aria-expanded={expanded}
          className="mt-4 inline-flex min-h-11 min-w-11 items-center rounded-full border border-gray-700 px-4 py-1.5 text-sm text-gray-300 hover:border-gray-500 hover:text-gray-100"
          onClick={() => setExpanded((prev) => !prev)}
          type="button"
        >
          {expanded ? t('research.flow.showLess') : t('research.flow.showMore')}
        </button>
      ) : null}
    </section>
  );
}
