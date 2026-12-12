'use client';

import dynamic from 'next/dynamic';
import { useT } from '@/lib/i18n/client';

// Frontera cliente para diferir las islas interactivas del panel DCA
// (evaluación manual y detalle de aciertos): el
// panel es contenido SSR al final de /watchlist, pero estos controles solo
// hacen falta al interactuar. dynamic() dentro de un server component no
// saca el chunk del bundle inicial, así que los dynamic() viven aquí.
function ControlFallback() {
  const t = useT();
  return <span role="status" aria-label={t('watchlist.lazy.loading')} className="inline-block h-8 w-24 animate-pulse rounded-md border border-gray-800 bg-gray-900/40" />;
}

export const LazyDcaEvaluateButton = dynamic(() => import('@/components/watchlist/DcaEvaluateButton'), { loading: () => <ControlFallback /> });
export const LazyDcaHitRatesPopover = dynamic(() => import('@/components/watchlist/DcaHitRatesPopover'), { loading: () => <ControlFallback /> });
export const LazyDcaWatchCardToggle = dynamic(() => import('@/components/watchlist/DcaWatchCardToggle'), { loading: () => <ControlFallback /> });
// A20 rendimiento: la lista de ajustes de avisos DCA es la última isla
// cliente del panel que aún entraba en el JS de primera carga de
// /watchlist (139,8 KB gzip medidos en prod main-a0826eb7). Vive al
// final de la página, dentro del disclosure del panel: diferida tras
// esta misma frontera, con hueco reservado para no mover el contenido.
function ListFallback() {
  const t = useT();
  return <div role="status" aria-label={t('watchlist.lazy.loading')} className="h-24 animate-pulse rounded-md border border-gray-800 bg-gray-900/40" />;
}

export const LazyDcaAlertSettingsList = dynamic(() => import('@/components/watchlist/DcaAlertSettingsList'), { loading: () => <ListFallback /> });
