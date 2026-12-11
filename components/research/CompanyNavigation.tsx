import Link from 'next/link';

import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';

import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { TABS, tabHref, tabOfView, type TabKey, type View } from '@/lib/research/research-views';

/** Nombre visible de cada pestaña (la clave y el `?view=` no cambian). */
const TAB_LABEL_KEYS = {
  resumen: 'research.tabs.resumen',
  valoracion: 'research.tabs.valoracion',
  fuentes: 'research.tabs.fuentes',
} as const satisfies Record<TabKey, string>;

/**
 * Navegación de la ficha de empresa: una barra de tres pestañas (auditoría 5,
 * 11-dic-2026, prioridad 9: Resumen, Valoración y finanzas, Datos y
 * fuentes). Sin fila de módulos ni cajón «Análisis avanzado»: los módulos
 * son secciones ancladas dentro de cada pestaña, a un toque desde esta fila.
 *
 * Móvil primero: las pestañas envuelven si no caben; ninguna queda detrás
 * de un carril horizontal en el primer pintado. `scroll={false}`
 * porque todas las pestañas son la MISMA ruta con otro `?view=`: sin el
 * atributo Next devolvía al usuario al inicio de la página (bug del
 * 19-oct-2026). La marca teal fina dice «estás aquí», como la barra del
 * sidebar.
 */
export function CompanyNavigation({ ticker, activeView, locale = 'es' }: { ticker: string; activeView: View; locale?: Locale }) {
  const activeTab = tabOfView(activeView);
  const t = createTranslator(locale);
  return (
    <nav
      aria-label={t('research.companyNav.aria')}
      className="-mx-1 flex flex-wrap gap-x-1 gap-y-1 border-b border-gray-700/50 px-1 pb-px sm:gap-x-1.5"
      data-testid="company-navigation"
    >
      {TABS.map((tab) => (
        <Link
          aria-current={activeTab === tab.key ? 'page' : undefined}
          className={`inline-flex min-h-[44px] max-w-full items-center break-words rounded-t-lg border-b-2 px-3 py-2.5 sm:px-3.5 text-sm font-medium transition-colors ${activeTab === tab.key ? 'border-teal-400 bg-surface-2/40 text-gray-50' : 'border-transparent text-gray-500 hover:bg-surface-2/30 hover:text-gray-200'}`}
          href={tabHref(ticker, tab.key)}
          key={tab.key}
          // Sin prefetch: las 3 pestañas entran en viewport a la vez y cada
          // prefetch dispara el render RSC completo de esa vista (medido en
          // prod 5-nov-2026: 5-6 peticiones _rsc por ficha, 200-450 ms de
          // servidor cada una, con workspaces de backend por pestaña). Con la
          // VM al límite eso multiplica CPU por vistas que quizá no se abran;
          // al pulsar, la navegación tarda lo mismo que hoy el prefetch.
          prefetch={false}
          scroll={false}
        >
          {t(TAB_LABEL_KEYS[tab.key])}
          <LinkPendingIndicator />
        </Link>
      ))}
    </nav>
  );
}
