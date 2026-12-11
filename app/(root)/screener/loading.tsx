import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /screener: pestañas de vista, título, aviso de mercado
 * completo, barra de filtros y la tabla de oportunidades con la tarjeta de
 * índices. Sin loading.tsx propio, la espera caía en el genérico de (root).
 * La tabla de oportunidades ya se muestra como cards apiladas en <md.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <LoadingShell label={ti('common.states.loading')} className="mx-auto w-full max-w-full min-w-0 space-y-6 overflow-x-clip" contentClassName="flex flex-col gap-6">
        <div className="flex gap-2">
          {Array.from({ length: 5 }).map((_, index) => (
            <Skeleton className="h-9 w-24 rounded-full" key={index} />
          ))}
        </div>
        <div className="flex items-baseline gap-3">
          <Skeleton className="h-7 w-48" />
          <Skeleton className="h-3 w-32" />
        </div>
        <Skeleton className="h-16 w-full rounded-lg" />
        <Skeleton className="h-12 w-full rounded-lg" />
        <div className="grid min-w-0 grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(18rem,0.4fr)]">
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-5 w-56" />
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton className="mb-3 h-12 w-full last:mb-0" key={index} />
            ))}
          </Card>
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-5 w-32" />
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton className="mb-3 h-8 w-full last:mb-0" key={index} />
            ))}
          </Card>
        </div>
     </LoadingShell>
  );
}
