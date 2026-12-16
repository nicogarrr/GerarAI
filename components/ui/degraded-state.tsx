'use client';

import { useEffect, useState, type ReactNode } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AlertTriangle, RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useT, useFormat } from '@/lib/i18n/client';
// El plazo vive en un módulo compartido sin 'use client': las páginas
// servidor interpolan los segundos en el aviso y desde aquí llegarían como
// referencia cliente, no como número (ver lib/ui/degraded-timeout.ts).
import { DEGRADED_TIMEOUT_MS } from '@/lib/ui/degraded-timeout';

type DegradedStateProps = {
  /** Qué no se pudo cargar, en español y sin jerga interna. */
  title: string;
  /** Qué pasó y qué puede hacer el usuario. */
  description: string;
  /** Hora a la que se detectó el fallo, como texto ya traducido
   * («Fallo detectado a las 14:32:05»). */
  failedAtText?: string;
  /** Texto del botón de reintento. */
  retryLabel: string;
  /** Destino explícito del reintento (p. ej. la URL con filtro y página
   *  conservados). Si viene, el botón es un enlace a esa URL en vez de un
   *  `router.refresh()`. */
  retryHref?: string;
  /** Acción secundaria (p. ej. enlace a donde conseguir el dato). */
  action?: ReactNode;
  /**
   * Qué hace «Reintentar». Por defecto `router.refresh()`: vuelve a ejecutar
   * las lecturas del servidor de la página actual. Un enlace a la misma URL
   * también valdría, pero un refresh conserva la posición y el estado local.
   */
  onRetry?: () => void;
  /** Reintento en curso: botón bloqueado hasta que responda o venza el plazo. */
  retryDisabled?: boolean;
};

/**
 * Estado de error único y reutilizable: un
 * solo mensaje claro, la hora del fallo y un botón «Reintentar» que de verdad
 * re-ejecuta la lectura. Sin contador «intento X de 4»: el estado final es
 * este componente, y no se reinicia solo (ver
 * components/system/BackendOfflineAutoRetry.tsx).
 */
export function DegradedState({
  title,
  description,
  failedAtText,
  retryLabel,
  retryHref,
  action,
  onRetry,
  retryDisabled,
}: DegradedStateProps) {
  const router = useRouter();
  return (
    <div
      className="flex flex-col items-start gap-3 rounded-xl border border-gray-700/60 bg-gray-800/20 p-4 text-sm sm:p-5"
      role="alert"
    >
      <p className="flex items-center gap-2 font-semibold text-gray-300">
        <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
        {title}
      </p>
      <p className="leading-6 text-gray-300">{description}</p>
      {failedAtText ? <p className="text-xs text-gray-500">{failedAtText}</p> : null}
      <div className="flex flex-wrap items-center gap-3">
        {retryHref ? (
          <Link
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg bg-gray-700/40 px-4 py-2 font-medium text-gray-200 hover:bg-gray-700/60"
            href={retryHref}
          >
            <RefreshCcw aria-hidden="true" className="h-4 w-4" />
            {retryLabel}
          </Link>
        ) : (
          <Button
            aria-busy={retryDisabled || undefined}
            className="min-h-[44px]"
            disabled={retryDisabled}
            onClick={onRetry ?? (() => router.refresh())}
            type="button"
          >
            <RefreshCcw aria-hidden="true" className="h-4 w-4" />
            {retryLabel}
          </Button>
        )}
        {action}
      </div>
    </div>
  );
}

type TimedFallbackProps = {
  /** Esqueleto que se muestra mientras la lectura está dentro del plazo. */
  skeleton: ReactNode;
  /** Plazo en ms; por defecto DEGRADED_TIMEOUT_MS. */
  timeoutMs?: number;
  title: string;
  description: string;
  retryLabel: string;
  /** Las rutas con LoadingShell pueden mantener el destino del salto al agotar el plazo. */
  timeoutMainClassName?: string;
  action?: ReactNode;
};

/**
 * Envoltorio de un `fallback` de <Suspense>: pinta el esqueleto y, pasado el
 * plazo sin datos, lo sustituye por <DegradedState> con reintento. Cuando los
 * datos llegan, React desmonta el fallback (y su temporizador) y pinta el
 * contenido: el error solo existe mientras la lectura sigue pendiente.
 */
export function TimedFallback({
  skeleton,
  timeoutMs = DEGRADED_TIMEOUT_MS,
  title,
  description,
  retryLabel,
  timeoutMainClassName,
  action,
}: TimedFallbackProps) {
  const t = useT();
  const fmt = useFormat();
  const [timedOut, setTimedOut] = useState(false);
  const [failedAt, setFailedAt] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      // Hora con el locale de la APP, no el del navegador: un usuario con
      // la app en español y el navegador en-US veía «2:05:30 PM» (UI-01).
      setFailedAt(fmt.formatUserDateTime(new Date(), { hour: '2-digit', minute: '2-digit', second: '2-digit' }));
      setTimedOut(true);
    }, timeoutMs);
    return () => clearTimeout(timer);
  }, [timeoutMs]);

  if (!timedOut) return <>{skeleton}</>;
  const fallback = (
    <DegradedState
      action={action}
      description={description}
      failedAtText={failedAt ? t('ui.system.failedAt', { time: failedAt }) : undefined}
      retryLabel={retryLabel}
      title={title}
    />
  );
  if (timeoutMainClassName === undefined) return fallback;
  return <main id="content" tabIndex={-1} className={timeoutMainClassName}>{fallback}</main>;
}
