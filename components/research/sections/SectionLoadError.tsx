import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { EmptyState } from '@/components/ui/empty-state';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

/**
 * Aviso inline de una sección de la ficha cuya lectura falló: nunca vacío
 * fingido ni pestaña entera caída. Reintentar refresca la vista o vuelve a su URL explícita.
 */
export function SectionLoadError({ retryHref, title, locale = DEFAULT_LOCALE, reload = false }: { retryHref?: string; title: string; locale?: Locale; reload?: boolean }) {
  const t = createTranslator(locale);
  const retryClass = "inline-flex min-h-[44px] items-center rounded-lg border border-gray-700 px-4 text-sm text-teal-300 hover:border-teal-700 hover:text-teal-200";
  return (
    <div className="space-y-3">
      <EmptyState title={t('research.sectionLoadError', { title })} />
      {retryHref ? <a className={retryClass} href={retryHref}>{t('common.actions.retry')}</a>
        : <ResearchRetryButton className={retryClass} reload={reload} label={t('common.actions.retry')} />}
    </div>
  );
}
