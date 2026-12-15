'use client';

import Link from 'next/link';
import { ArrowUpRight } from 'lucide-react';

import { NAV_SECTIONS, flattenNavItems, type NavItem } from '@/lib/constants';
import { useT } from '@/lib/i18n/client';
import { useExperienceMode } from '@/components/ui/experience-mode';
import { plainDescriptionKey, plainLabelKey } from '@/lib/ui/experience-mode';

/**
 * Índice real de un hub: enlaza TODOS sus hijos del menú lateral
 * (NAV_SECTIONS, la única fuente), en el mismo orden. Antes Explorar
 * escondía hijos con una curaduría propia y Investigación, Comunidad y
 * Estrategia no enlazaban ninguno: a sus hijos solo se llegaba por el
 * lateral, y en móvil ni eso se ve sin abrir el cajón.
 *
 * La descripción de una línea sale del catálogo (ROUTE_CATALOG) cuando
 * existe; sin descripción la tarjeta es solo el destino, sin texto de
 * relleno. Solo hijos del hub: nada de tarjetas extra de otro hub
 * (Cripto y Calendario macro salían también en Explorar siendo hijos de
 * Mercados: duplicaban su índice, el acordeón y el buscador).
 *
 * `compact` es la fila de accesos para los hubs que son página de trabajo
 * y no índice (Cartera, Mercados): enlaza los mismos hijos sin interponer
 * una rejilla de tarjetas sobre el contenido que se viene a usar.
 */
export function HubChildren({
  hubHref,
  compact = false,
}: {
  hubHref: string;
  compact?: boolean;
}) {
  const t = useT();
  const mode = useExperienceMode();
  const hub = NAV_SECTIONS.flatMap((section) => section.items).find(
    (item) => item.href === hubHref,
  );
  const catalog = flattenNavItems();
  const withDescription = (item: NavItem): NavItem => ({
    ...item,
    descriptionKey:
      item.descriptionKey ??
      catalog.find((entry) => entry.href === item.href)?.descriptionKey,
  });
  const items = (hub?.children ?? []).map(withDescription);
  if (items.length === 0) return null;

  if (compact) {
    return (
      <nav aria-label={hub ? t(plainLabelKey(hub.labelKey, mode)) : undefined}>
        <ul className="flex touch-pan-x gap-2 overflow-x-auto overscroll-x-contain pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:flex-wrap sm:overflow-visible sm:pb-0">
          {items.map(({ href, labelKey, icon: Icon }) => (
            <li key={href} className="shrink-0">
              <Link
                href={href}
                className="inline-flex min-h-11 items-center gap-2 whitespace-nowrap rounded-lg border border-gray-700/60 bg-surface-1 px-3 text-sm text-gray-200 transition-colors hover:border-teal-500/40 hover:text-teal-300"
              >
                <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-300" />
                {t(plainLabelKey(labelKey, mode))}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
    );
  }

  return (
    <nav aria-label={hub ? t(plainLabelKey(hub.labelKey, mode)) : undefined}>
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map(({ href, labelKey, descriptionKey, icon: Icon }) => (
          <li key={href}>
            <Link
              href={href}
              className="surface-card group flex h-full flex-col rounded-xl border border-gray-700/60 bg-surface-1 p-4 transition-all hover:border-teal-500/40 hover:bg-surface-2/60"
            >
              <span className="flex items-center gap-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-teal-500/20 bg-teal-500/10">
                  <Icon aria-hidden="true" className="h-4.5 w-4.5 text-teal-300" />
                </span>
                <span className="min-w-0 flex-1 text-lg font-semibold tracking-tight text-gray-100">
                  {t(plainLabelKey(labelKey, mode))}
                </span>
                <ArrowUpRight
                  aria-hidden="true"
                  className="h-4 w-4 shrink-0 text-gray-500 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-teal-300"
                />
              </span>
              {descriptionKey ? (
                <span className="mt-2 text-sm leading-relaxed text-gray-400">
                  {t(plainDescriptionKey(descriptionKey, mode))}
                </span>
              ) : null}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
