'use server';

import { cookies, headers } from 'next/headers';
import { revalidatePath } from 'next/cache';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { parseTextSizeChoice, TEXT_SIZE_COOKIE, type TextSize } from '@/lib/ui/text-size';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type TextSizeUpdateResult =
  | { ok: true; size: TextSize }
  | { ok: false; message: string };

/**
 * Guardar el tamaño de letra en la cuenta: sigue al usuario entre
 * dispositivos, como el nivel de detalle. Solo se persiste un valor
 * canónico; cualquier otro se rechaza.
 */
export async function updateTextSize(raw: string): Promise<TextSizeUpdateResult> {
  const t = await getT();
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return { ok: false, message: t('ui.thesisCommunity.signIn') };
  const size = parseTextSizeChoice(raw);
  if (!size) return { ok: false, message: t('settings.textSize.invalid') };
  try {
    await callAuthEndpoint('/update-user', { textSize: size });
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    return { ok: false, message: t('settings.textSize.invalid') };
  }
  const store = await cookies();
  store.set(TEXT_SIZE_COOKIE, size, {
    path: '/', maxAge: 31536000, sameSite: 'lax',
  });
  revalidatePath('/', 'layout');
  return { ok: true, size };
}
