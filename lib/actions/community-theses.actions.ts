'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { components } from '@/lib/research/openapi.generated';

/**
 * Comunidad de tesis: publicar la propia (privada/pública/de pago preparado),
 * adoptar la ajena en mi Cerebro y sincronizar versiones/correcciones.
 * El pago no cobra: el backend responde `prepared_no_charge` hasta que
 * existan Stripe y revisión legal.
 */

// Tipos del contrato OpenAPI generado (response_model en el backend):
// si el backend cambia la forma, estos tipos cambian al regenerar y el
// frontend deja de compilar en vez de tipar a mano contra un dict.
export type CommunityThesis = components['schemas']['CommunityThesisOut'];

export type CommunityThesisCorrection = Omit<
  components['schemas']['CommunityThesisCorrectionOut'], 'citation'
> & {
  citation: {
    page_number?: number | null;
    claimed_per?: number;
    actual_per?: number;
    updated_at?: string | null;
    news_title?: string;
    news_url?: string | null;
    news_source?: string;
    news_date?: string | null;
  };
};

export type CommunityThesisDetail = Omit<
  components['schemas']['CommunityThesisDetailOut'], 'corrections'
> & { corrections: CommunityThesisCorrection[] };

export type CommunityThesisComment =
  components['schemas']['CommunityThesisCommentOut'];

export type CommunityNotification =
  components['schemas']['CommunityNotificationOut'];

export type CommunityThesisActionResult =
  | { ok: true; message?: string }
  | { ok: false; message: string };

const BASE = '/api/community-theses';

export async function getCommunityTheses(query?: string): Promise<CommunityThesis[] | null> {
  try {
    const suffix = query?.trim() ? `?q=${encodeURIComponent(query.trim().slice(0, 120))}` : '';
    const data = await researchRequest<{ items?: CommunityThesis[] }>(`${BASE}${suffix}`, { timeoutMs: 8_000 });
    return Array.isArray(data?.items) ? data.items : [];
  } catch {
    return null;
  }
}

export async function getCommunityThesisDetail(
  id: number,
): Promise<CommunityThesisDetail | null> {
  try {
    return await researchRequest<CommunityThesisDetail>(
      `${BASE}/${encodeURIComponent(String(id))}`, { timeoutMs: 15_000 },
    );
  } catch {
    return null;
  }
}

async function run(task: () => Promise<string | undefined>): Promise<CommunityThesisActionResult> {
  await requireAuthenticatedUser();
  try {
    const message = await task();
    revalidatePath('/comunidad');
    return message ? { ok: true, message } : { ok: true };
  } catch (error) {
    if (error instanceof AppError && error.statusCode < 500) {
      return { ok: false, message: await backendMessageForRequest(error.message) };
    }
    return { ok: false, message: 'No se pudo completar la operación. Inténtalo de nuevo.' };
  }
}

export async function uploadCommunityThesis(
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const file = formData.get('file');
    if (!(file instanceof File) || file.size === 0) {
      throw new AppError('Elige el archivo de tu tesis.', 'INPUT', 422);
    }
    const priceEur = String(formData.get('price_eur') ?? '').trim().replace(',', '.');
    formData.delete('price_eur');
    if (priceEur) {
      const cents = Math.round(Number(priceEur) * 100);
      if (!Number.isFinite(cents) || cents <= 0) {
        throw new AppError('El precio debe ser mayor que cero.', 'INPUT', 422);
      }
      formData.set('price_cents', String(cents));
    }
    for (const key of ['ticker', 'summary']) {
      if (!String(formData.get(key) ?? '').trim()) formData.delete(key);
    }
    await researchRequest(`${BASE}/upload`, { method: 'POST', body: formData, timeoutMs: 50_000 });
    return undefined;
  });
}

export async function uploadCommunityThesisVersion(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const file = formData.get('file');
    if (!(file instanceof File) || file.size === 0) {
      throw new AppError('Elige el archivo de la nueva versión.', 'INPUT', 422);
    }
    await researchRequest(
      `${BASE}/${encodeURIComponent(String(id))}/version`,
      { method: 'POST', body: formData, timeoutMs: 50_000 },
    );
    return undefined;
  });
}

const post = (id: number, suffix: string) => () =>
  researchRequest(`${BASE}/${encodeURIComponent(String(id))}${suffix}`, { method: 'POST' });

export async function adoptCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/adopt')(); return undefined; });
}

export async function syncCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/sync')(); return undefined; });
}

export async function unadoptCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => {
    await researchRequest(`${BASE}/${encodeURIComponent(String(id))}/adopt`, { method: 'DELETE' });
    return undefined;
  });
}

export async function checkCommunityThesisCorrections(
  id: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const data = await researchRequest<{ corrections_created?: number; corrections_count?: number }>(
      `${BASE}/${encodeURIComponent(String(id))}/corrections/check`, { method: 'POST' },
    );
    const created = data?.corrections_created ?? 0;
    return created > 0
      ? `El Cerebro ha marcado ${created} corrección(es) con cita.`
      : 'El Cerebro no ha encontrado errores nuevos que corregir.';
  });
}

export async function checkoutCommunityThesis(
  id: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const data = await researchRequest<{ message?: string; charged?: boolean }>(
      `${BASE}/${encodeURIComponent(String(id))}/checkout`, { method: 'POST' },
    );
    return data?.message ?? 'Pago preparado: todavía no se cobra nada.';
  });
}

export async function updateCommunityThesisVisibility(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const priceEur = String(formData.get('price_eur') ?? '').trim().replace(',', '.');
    await researchRequest(`${BASE}/${encodeURIComponent(String(id))}/visibility`, {
      method: 'PATCH',
      body: jsonBody({
        visibility: String(formData.get('visibility') ?? 'private'),
        price_cents: priceEur ? Math.round(Number(priceEur) * 100) : null,
      }),
    });
    return undefined;
  });
}

export async function toggleCommunityThesisLike(
  id: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/like')(); return undefined; });
}

export async function forkCommunityThesis(
  id: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/fork')(); return undefined; });
}

export async function getCommunityThesisComments(
  id: number,
): Promise<CommunityThesisComment[]> {
  try {
    const data = await researchRequest<{ items?: CommunityThesisComment[] }>(
      `${BASE}/${encodeURIComponent(String(id))}/comments`, { timeoutMs: 8_000 },
    );
    return Array.isArray(data?.items) ? data.items : [];
  } catch {
    return [];
  }
}

export async function commentCommunityThesis(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const body = String(formData.get('body') ?? '').trim();
    if (!body) throw new AppError('Escribe un comentario.', 'INPUT', 422);
    await researchRequest(`${BASE}/${encodeURIComponent(String(id))}/comments`, {
      method: 'POST',
      body: jsonBody({ body }),
    });
    return undefined;
  });
}

export async function deleteCommunityThesisComment(
  id: number,
  commentId: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    await researchRequest(
      `${BASE}/${encodeURIComponent(String(id))}/comments/${encodeURIComponent(String(commentId))}`,
      { method: 'DELETE' },
    );
    return undefined;
  });
}

export async function getCommunityNotifications(): Promise<{
  items: CommunityNotification[];
  channels: { email: boolean; push: boolean };
} | null> {
  try {
    const data = await researchRequest<{
      items?: CommunityNotification[];
      channels?: { email: boolean; push: boolean };
    }>(`${BASE}/notifications`, { timeoutMs: 8_000 });
    return {
      items: Array.isArray(data?.items) ? data.items : [],
      channels: data?.channels ?? { email: false, push: false },
    };
  } catch {
    return null;
  }
}
