import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

export type OverviewMarketRead =
  | { offline: false; market: CompanyMarketSnapshot }
  | { offline: true };

/**
 * Lectura de market del Resumen. Solo una caida RECONOCIDA del motor (predicado
 * inyectado) degrada a `offline` (la pagina pinta BackendOffline reintentable);
 * cualquier otro error (4xx, auth, programacion) se relanza al error boundary.
 */
export async function readOverviewMarket(
  market: Promise<CompanyMarketSnapshot>,
  isUnavailable: (error: unknown) => boolean,
): Promise<OverviewMarketRead> {
  try {
    return { offline: false, market: await market };
  } catch (error) {
    if (isUnavailable(error)) return { offline: true };
    throw error;
  }
}

/** Precio real para el panel de Resumen: el del market, o null (nunca un valor inventado). */
export function overviewLivePrice(market: CompanyMarketSnapshot | null | undefined): number | null {
  return market?.quote?.price ?? null;
}
