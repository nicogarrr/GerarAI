'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';

/**
 * El lote en frío se calcula en fondo en el motor y llega por trozos:
 * esta vista reintenta sola con espera creciente (3/5/8/13/21/34 s)
 * hasta que el ranking completo sustituye al parcial o al aviso de
 * «preparando». No es el reintento de motor caído (BackendOfflineAutoRetry,
 * con su ciclo de sesión): aquí el motor sí responde, solo está
 * calculando, y agotar aquel ciclo dejaba el parcial congelado.
 * Tope de ~90 s por montaje: si el cálculo se cuelga, queda el aviso con
 * reintento manual, no un sondeo eterno.
 */
const RETRY_DELAYS_MS = [3000, 5000, 8000, 13000, 21000, 34000];

export function RecommendationsPendingRetry() {
  const t = useT();
  const router = useRouter();
  const [attempt, setAttempt] = useState(0);
  const exhausted = attempt >= RETRY_DELAYS_MS.length;

  useEffect(() => {
    if (exhausted) return;
    const timer = setTimeout(() => {
      setAttempt((value) => value + 1);
      router.refresh();
    }, RETRY_DELAYS_MS[attempt]);
    return () => clearTimeout(timer);
  }, [attempt, exhausted, router]);

  // Al agotarse el sondeo el texto dice «pulsa Reintentar», pero en las
  // vistas parcial/obsoleta no había ningún botón: el «Calculando…»
  // quedaba congelado hasta recargar a mano. El botón reinicia el
  // ciclo de sondeo y refresca al instante.
  if (!exhausted) {
    return (
      <p className="text-xs text-teal-300/80" role="status">
        {t('recommendations.page.preparingWaiting')}
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-center gap-2 text-xs text-teal-300/80" role="status">
      {t('recommendations.page.preparingDone')}
      <button
        type="button"
        className="inline-flex min-h-11 items-center rounded-md px-2 font-semibold text-teal-200 underline underline-offset-4 hover:bg-gray-800 focus-visible:outline-2 focus-visible:outline-teal-300"
        onClick={() => { setAttempt(0); router.refresh(); }}
      >
        {t('common.actions.retry')}
      </button>
    </p>
  );
}
