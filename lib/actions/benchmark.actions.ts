'use server';

import { headers } from 'next/headers';
import { revalidatePath } from 'next/cache';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { parseBenchmarkSpec } from '@/lib/portfolio/benchmark-catalog';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

/**
 * Guardar la referencia de comparación elegida en el documento de usuario
 * (preset o combinación a medida). Solo se guarda una especificación que
 * el catálogo valida: lo que no suma 100 o sale del catálogo no se guarda
 * «arreglado», se rechaza.
 */
export async function updateBenchmarkPreference(formData: FormData): Promise<void> {
  const t = await getT();
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return;
  const parsed = parseBenchmarkSpec(formData.get('benchmark'));
  if (!parsed) return;
  try {
    await callAuthEndpoint('/update-user', { benchmarkPreference: parsed.spec });
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      throw new Error(t('auth.endpointErrors.unavailable'));
    }
    return;
  }
  revalidatePath('/portfolio/intelligence');
}
