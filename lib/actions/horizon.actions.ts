'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { isTradingHorizon, type TradingHorizon } from '@/lib/profile/horizon';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type HorizonUpdateResult =
  | { ok: true; horizon: TradingHorizon }
  | { ok: false; message: string };

/** Guardar el horizonte (intradía/corto/medio/largo) en el documento de usuario. */
export async function updateTradingHorizon(raw: string): Promise<HorizonUpdateResult> {
  const t = await getT();
  try {
    const auth = await getAuth();
    const session = await auth.api.getSession({ headers: await headers() });
    if (!session?.user?.id) return { ok: false, message: t('ui.thesisCommunity.signIn') };
    if (!isTradingHorizon(raw)) return { ok: false, message: t('settings.horizon.invalid') };
    await callAuthEndpoint('/update-user', { tradingHorizon: raw });
    return { ok: true, horizon: raw };
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    return { ok: false, message: t('errors.mutationFailed') };
  }
}
