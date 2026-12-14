'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { parseHomeLayout, serializeHomeLayout } from '@/lib/home/home-layout';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type HomeLayoutUpdateResult =
  | { ok: true; spec: string }
  | { ok: false; message: string };

/**
 * Guardar el Inicio configurable (vista, orden y bloques ocultos) en el
 * documento de usuario: la preferencia sigue a la cuenta entre
 * dispositivos. Solo se guarda la spec canónica que produce
 * `serializeHomeLayout` tras validarla entera; una spec ilegible no se
 * persiste tal cual.
 */
export async function updateHomeLayout(raw: string): Promise<HomeLayoutUpdateResult> {
  const t = await getT();
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return { ok: false, message: t('ui.thesisCommunity.signIn') };
  const layout = parseHomeLayout(raw);
  if (!layout) return { ok: false, message: t('home.customize.invalid') };
  const spec = serializeHomeLayout(layout);
  try {
    await callAuthEndpoint('/update-user', { homeLayout: spec });
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    return { ok: false, message: t('home.customize.invalid') };
  }
  return { ok: true, spec };
}
