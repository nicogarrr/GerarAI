import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto completo de /calendar y sus subrutas (dividendos, resultados,
 * IPOs, suscripción): espeja la página real (cabecera con kicker, título,
 * rango y conteo; pestañas Calendario/Alertas; lista de eventos por día en
 * tarjetas) en vez del genérico de (root), que pintaba tres tarjetas KPI y
 * una lista ancha que no se parecen a esta pantalla y desplazaban todo al
 * llegar los datos. Las subrutas esperan su lectura del backend antes de
 * pintar (dividendos/IPOs/resultados), así que sin frontera propia la
 * navegación se quedaba en el esqueleto genérico hasta el final.
 *
 * Mismo patrón que el resto de rutas: LoadingShell accesible y TimedFallback
 * con plazo (15 s); pasado el plazo, error declarado con reintento en vez de
 * esqueleto sin fin. No inventa cifras: solo barras.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
        <LoadingShell
          label={ti('common.states.loading')}
          className="mx-auto flex w-full max-w-4xl flex-col gap-4"
          contentClassName="flex flex-col gap-4"
        >
          {/* Cabecera (PageHeader): kicker, título, rango y conteo. */}
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex flex-col gap-2">
                <Skeleton className="h-3 w-32" />
                <Skeleton className="h-9 w-64 max-w-full" />
                <Skeleton className="h-4 w-72 max-w-full" />
              </div>
              <Skeleton className="h-9 w-36 rounded-lg" />
            </div>
            {/* Pestañas Calendario / Alertas. */}
            <div className="flex gap-2">
              <Skeleton className="h-11 w-28 rounded-lg" />
              <Skeleton className="h-11 w-24 rounded-lg" />
            </div>
          </div>
          {/* Lista de eventos: tarjetas por día, como CalendarListSkeleton. */}
          <div className="flex flex-col gap-4">
            {Array.from({ length: 3 }).map((_, index) => (
              <Card className="p-4" key={index}>
                <Skeleton className="h-4 w-40" />
                <Skeleton className="mt-3 h-10 w-full" />
                <Skeleton className="mt-2 h-10 w-full" />
              </Card>
            ))}
          </div>
        </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
