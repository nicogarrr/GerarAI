import { CompanyNavigationTabs, type CompanyNavigationTab } from './CompanyNavigationTabs';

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
 * Componente de servidor fino: traduce las etiquetas y delega la fila en
 * `CompanyNavigationTabs` (cliente), que vigila que la navegación suave se
 * confirme y ofrece la carga completa si se atasca (auditoría 6, hallazgo 2).
 */
export function CompanyNavigation({ ticker, activeView, locale = 'es' }: { ticker: string; activeView: View; locale?: Locale }) {
  const activeTab = tabOfView(activeView);
  const t = createTranslator(locale);
  const tabs: CompanyNavigationTab[] = TABS.map((tab) => ({
    key: tab.key,
    href: tabHref(ticker, tab.key),
    label: t(TAB_LABEL_KEYS[tab.key]),
    active: activeTab === tab.key,
  }));
  return (
    <CompanyNavigationTabs tabs={tabs} activeTab={activeTab} ariaLabel={t('research.companyNav.aria')} ticker={ticker} />
  );
}
