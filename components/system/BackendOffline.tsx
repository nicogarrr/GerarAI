import { RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { BackendOfflineAutoRetry, ScopedBackendOfflineRetry } from '@/components/system/BackendOfflineAutoRetry';
import { getLocale, getT } from '@/lib/i18n/server';

type Props = {
  /** Nombre de la pantalla afectada, p. ej. "Tu cartera". */
  feature: string;
  /** Ruta a la que vuelve el botón Reintentar (la propia página). */
  retryHref: string;
  /**
   * `main` para una página completa; `section` cuando el estado se pinta
   * dentro del `<main>` de la página (una vista embebida) y repetir el
   * landmark anidaría dos `<main>`.
   */
  as?: 'main' | 'section';
  headingLevel?: 1 | 2;
  scopedRetry?: boolean;
};

/**
 * Estado amable para páginas que dependen del backend FastAPI cuando la
 * consulta falla. Sustituye al crash de Server Components (error #441) por una
 * explicación accionable. Mismo patrón que el empty state de /screener.
 */
export default async function BackendOffline({ feature, retryHref, as = 'main', headingLevel = 1, scopedRetry = false }: Props) {
  const t = await getT();
  const locale = await getLocale();
  // Hora del fallo: el estado de error la muestra
  // para que el usuario sepa si el fallo es de ahora o de hace un rato.
  // Hora de Madrid con su sigla, como /estado y la banda global: sin
  // timeZone este componente servidor pintaba la hora UTC del proceso,
  // una hora menos que el resto de la app en invierno.
  const failedAt = new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Europe/Madrid',
    timeZoneName: 'short',
  }).format(new Date());
  const Tag = as;
  const Heading = headingLevel === 2 ? 'h2' : 'h1';
  return (
    <Tag
      {...(as === 'main' ? { id: 'content', tabIndex: -1 } : {})}
      // La banda global de mantenimiento la lee para no duplicar este mismo
      // mensaje cuando la página ya lo explica a pantalla completa.
      data-backend-offline
      className="mx-auto flex w-full max-w-2xl flex-col items-center gap-5 px-4 py-24 text-center"
    >
      <span className="rounded-full border border-gray-700/60 bg-gray-800/40 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-gray-400">
        {t('ui.system.badge')}
      </span>
      <Heading className="text-2xl font-bold text-gray-100">
        {t('ui.system.unavailable', { feature })}
      </Heading>
      <p className="max-w-md text-sm leading-6 text-gray-400">
        {t('ui.system.needsServer')}
      </p>
      {/* Reintento manual con carga COMPLETA de la página (ancla nativa),
        no con `<Link>` de Next: un Link a la MISMA URL es un no-op del App
        Router y el botón no hacía nada visible. La recarga NO reinicia el
        ciclo de reintento automático: su estado persiste en sessionStorage
        y un ciclo agotado sigue agotado hasta que expira su ventana. */}
      <Button asChild className="min-h-[44px] px-6">
        <a href={retryHref}>
          <RefreshCcw aria-hidden="true" className="h-4 w-4" />
          {t('common.actions.retry')}
        </a>
      </Button>
      {scopedRetry ? <ScopedBackendOfflineRetry /> : <BackendOfflineAutoRetry />}
      <p className="text-xs text-gray-500">
        {t('ui.system.failedDetail')}
      </p>
      <p className="text-xs text-gray-500">{t('ui.system.failedAt', { time: failedAt })}</p>
    </Tag>
  );
}
