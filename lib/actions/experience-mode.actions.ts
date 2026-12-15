'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { parseExperienceModeChoice, type ExperienceMode } from '@/lib/ui/experience-mode';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type ExperienceModeUpdateResult =
  | { ok: true; mode: ExperienceMode }
  | { ok: false; message: string };

/**
 * Guardar el nivel de detalle (Simple/Intermedio/Experto) en la cuenta:
 * la elección sigue al usuario entre dispositivos, como el horizonte.
 * Solo se persiste el valor canónico (`principiante`/`intermedio`/
 * `avanzado`); los alias visibles (`simple`/`experto`) se normalizan
 * antes de guardar y cualquier otro valor se rechaza.
 */
export async function updateExperienceMode(raw: string): Promise<ExperienceModeUpdateResult> {
  const t = await getT();
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return { ok: false, message: t('ui.thesisCommunity.signIn') };
  const mode = parseExperienceModeChoice(raw);
  if (!mode) return { ok: false, message: t('settings.experience.invalid') };
  try {
    await callAuthEndpoint('/update-user', { experienceMode: mode });
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    return { ok: false, message: t('settings.experience.invalid') };
  }
  return { ok: true, mode };
}
