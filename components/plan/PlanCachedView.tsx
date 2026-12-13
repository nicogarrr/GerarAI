'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect, useState, type ReactNode } from 'react';

import PlanView from '@/components/plan/PlanView';
import { readCachedPlan, type CachedPlan } from '@/lib/plan/plan-cache';
import { useT } from '@/lib/i18n/client';

/**
 * Vista guardada de /plan cuando el motor no responde: el plan de la
 * última lectura buena, con su fecha, en solo lectura (PlanView con
 * staleAt). Sin copia guardada se pinta `fallback` (el error honesto de
 * siempre, BackendOffline).
 *
 * La cabecera se replica aquí porque vive en la página (server), no en
 * PlanView.
 */
export function PlanCachedView({ userId, fallback }: { userId: string | null; fallback: ReactNode }) {
  const t = useT();
  const [snapshot, setSnapshot] = useState<CachedPlan | null>(null);
  const [checked, setChecked] = useState(false);

  const cache = usePrivateViewCache();
  useEffect(() => {
    let mounted = true;
    queueMicrotask(() => {
      if (!mounted) return;
      setSnapshot(userId ? readCachedPlan(cache, userId) : null);
      setChecked(true);
    });
    return () => { mounted = false; };
  }, [cache, userId]);

  // Antes de leer memoria de la pestaña no se pinta nada: un parpadeo del error
  // cuando sí hay copia sería mentir sobre el estado.
  if (!checked) return null;
  if (!snapshot) return <>{fallback}</>;

  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
      <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <h1 className="mt-1 text-3xl font-bold text-gray-100">{t('plan.title')}</h1>
        </div>
      </header>

      <PlanView
        initialPlan={snapshot.plan}
        initialContributions={snapshot.contributions}
        initialDrift={snapshot.drift}
        initialSplit={snapshot.split}
        currencyContractEnabled={snapshot.currencyContractEnabled}
        staleAt={snapshot.fetchedAt}
      />
    </main>
  );
}
