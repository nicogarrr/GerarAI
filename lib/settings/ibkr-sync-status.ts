import type { IBKRConnection } from '@/lib/actions/ibkr-settings.actions';

/** Días sin sincronizar a partir de los que Ajustes avisa: la sincronización es diaria y el extracto no puede tener más de 5 días. */
export const IBKR_STALE_AFTER_DAYS = 3;

export type IbkrSyncStatus =
  | { kind: 'not-connected' }
  | { kind: 'never' }
  | { kind: 'ok'; days: number }
  | { kind: 'stale'; days: number };

/** Estado de frescura de la conexión IBKR a partir de su última sincronización correcta. */
export function ibkrSyncStatus(
  ibkr: Pick<IBKRConnection, 'connected' | 'last_success_at'> | null,
  nowMs: number = Date.now(),
): IbkrSyncStatus {
  if (!ibkr || !ibkr.connected) return { kind: 'not-connected' };
  if (!ibkr.last_success_at) return { kind: 'never' };
  const parsed = Date.parse(ibkr.last_success_at);
  if (!Number.isFinite(parsed)) return { kind: 'never' };
  const days = Math.max(0, Math.floor((nowMs - parsed) / 86_400_000));
  return days >= IBKR_STALE_AFTER_DAYS ? { kind: 'stale', days } : { kind: 'ok', days };
}
