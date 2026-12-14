'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { AlertTriangle, Home, RotateCcw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { reportClientError } from '@/lib/report-client-error';
import { reloadPage } from '@/lib/reload-page';
import { reloadOnceForStaleDeployment } from '@/lib/errors/stale-deployment';

const BACKEND_UNAVAILABLE_RE =
  /fetch failed|econnrefused|backend_unavailable|external_api_error|networkerror|failed to fetch|etimedout/;

// Comprueba si el error corresponde a una indisponibilidad de red / backend
// sin clasificar erróneamente fallos de hidratación de React 19 (#441, #418, etc.).
function isBackendUnavailable(error: Error): boolean {
  const msg = (error.message || '').toLowerCase();
  if (/minified react error|hydration/.test(msg)) {
    return false;
  }
  return BACKEND_UNAVAILABLE_RE.test(msg);
}

/**
 * Vista compartida para los límites `error.tsx` de los grupos de rutas.
 */
export function RouteErrorView({
  error,
  reset,
  fallback,
}: {
  error: Error & { digest?: string };
  reset: () => void;
  /** Salida contextual además de Inicio (p. ej. el Grafo cae a Biblioteca). */
  fallback?: { href: string; labelKey: TranslationKey };
}) {
  const t = useT();
  useEffect(() => {
    console.error(error);
    reportClientError(error, 'boundary');
    // Versión anterior tras despliegue: recarga única automática.
    reloadOnceForStaleDeployment(error);
  }, [error]);

  // Auditoría 7 (escritorio): reset() solo no re-disparaba la carga — la
  // ficha volvía a pintar el mismo error sin re-ejecutar la lectura del
  // servidor y el botón parecía muerto. La recarga completa sí re-ejecuta
  // el render del servidor; reset() se sigue llamando para que el boundary
  // se limpie antes de recargar.
  const handleRetry = () => {
    reset();
    reloadPage();
  };

  // Ancho de escritorio (W17): la página de error era un texto centrado
  // con toda la pantalla negra vacía debajo. Ahora ocupa el alto visible
  // (centrada de verdad) y ofrece acciones útiles: reintentar o volver a
  // Inicio, en vez de dejar al usuario sin salida.
  return (
    <main id="content" tabIndex={-1} className="flex min-h-[60dvh] items-center justify-center px-4 py-8">
      <section aria-live="assertive" role="alert" className="mx-auto w-full max-w-2xl rounded-lg border border-red-900/70 bg-red-950/20 p-6">
        <div className="flex items-start gap-3">
          <AlertTriangle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-red-300" />
          <div className="flex-1">
            <h1 className="text-lg font-semibold text-gray-100">{t('ui.rootError.title')}</h1>
            <p className="mt-2 text-sm leading-6 text-gray-300">
              {isBackendUnavailable(error)
                ? t('ui.rootError.backendDown')
                : t('ui.rootError.unexpected')}
            </p>
            {error.digest ? <p className="mt-2 text-xs text-gray-500">{t('ui.rootError.reference', { digest: error.digest })}</p> : null}
            <div className="mt-4 flex flex-wrap gap-2">
              <Button className="min-h-11" onClick={handleRetry} type="button" variant="outline">
                <RotateCcw aria-hidden="true" className="h-4 w-4" />
                {t('ui.rootError.retry')}
              </Button>
              {fallback ? (
                <Button asChild className="min-h-11" type="button" variant="ghost">
                  <Link href={fallback.href}>{t(fallback.labelKey)}</Link>
                </Button>
              ) : null}
              <Button asChild className="min-h-11" type="button" variant="ghost">
                <Link href="/inicio">
                  <Home aria-hidden="true" className="h-4 w-4" />
                  {t('ui.rootError.goHome')}
                </Link>
              </Button>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
