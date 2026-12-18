'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { createTranslator } from '@/lib/i18n/translate';
import { ThesisInputError } from '@/lib/research/thesis-social-input';
import { backendMessageForRequest, requestLocale } from '@/lib/research/backend-error-locale';
import {
  normalizeCommunityTicker,
  resolveVisibilityPrice,
  validateThesisFile,
  validateThesisTitle,
} from '@/lib/research/community-thesis-input';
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
  | { ok: true; message?: string; correctionsPreview?: CommunityThesisCorrection[] }
  | { ok: false; message: string };

const BASE = '/api/community-theses';

// Igual que los IDs de foro: las columnas PostgreSQL son enteros de 32 bits.
// La anotación number no es una validación de las entradas de Server Action.
function pathId(id: number, entity: 'tesis' | 'comentario'): number {
  if (!Number.isSafeInteger(id) || id < 1 || id > 2_147_483_647) {
    throw new ThesisInputError(entity === 'tesis' ? 'errors.thesisInput.thesisId' : 'errors.thesisInput.commentId');
  }
  return id;
}

export type CommunityThesisPage = {
  items: CommunityThesis[];
  total: number;
  offset: number;
  hasMore: boolean;
  nextOffset: number | null;
};

function pageOf<T>(data: {
  items?: T[]; total?: number; offset?: number;
  has_more?: boolean; next_offset?: number | null;
} | null | undefined, offset: number): {
  items: T[]; total: number; offset: number;
  hasMore: boolean; nextOffset: number | null;
} | null {
  if (!Array.isArray(data?.items)) return null;
  const total = Number.isSafeInteger(data.total) && (data.total as number) >= data.items.length
    ? data.total as number : offset + data.items.length;
  const nextOffset = Number.isSafeInteger(data.next_offset)
    && (data.next_offset as number) > offset ? data.next_offset as number : null;
  return {
    items: data.items,
    total,
    offset,
    hasMore: data.has_more === true && nextOffset !== null,
    nextOffset,
  };
}

// Lecturas de Comunidad sin reintento tras timeout (como hub, listas y
// perfiles): con reintento, 8 s se convertian en 8+1+8=17 s de esqueleto
// y el detalle en 15+1+8=24 s. Un intento dentro de presupuesto o no
// disponible declarado con reintento manual.
export async function getCommunityTheses(
  query?: string,
  offset = 0,
): Promise<CommunityThesisPage | null> {
  try {
    const safeOffset = Number.isSafeInteger(offset) && offset > 0 ? offset : 0;
    const params = new URLSearchParams();
    if (query?.trim()) params.set('q', query.trim().slice(0, 120));
    if (safeOffset > 0) params.set('offset', String(safeOffset));
    const suffix = params.size ? `?${params}` : '';
    const data = await researchRequest<{
      items?: CommunityThesis[]; total?: number; offset?: number;
      has_more?: boolean; next_offset?: number | null;
    }>(`${BASE}${suffix}`, { timeoutMs: 8_000, retryOnTimeout: false });
    return pageOf(data, safeOffset);
  } catch {
    return null;
  }
}

export async function getCommunityThesisDetail(
  id: number,
): Promise<CommunityThesisDetail | null> {
  try {
    return await researchRequest<CommunityThesisDetail>(
      `${BASE}/${pathId(id, 'tesis')}`, { timeoutMs: 15_000, retryOnTimeout: false },
    );
  } catch {
    return null;
  }
}

async function run(task: () => Promise<string | undefined | { correctionsPreview: CommunityThesisCorrection[] }>): Promise<CommunityThesisActionResult> {
  await requireAuthenticatedUser();
  try {
    const response = await task();
    if (typeof response === 'object') return { ok: true, ...response };
    revalidatePath('/comunidad');
    return response ? { ok: true, message: response } : { ok: true };
  } catch (error) {
    if (error instanceof ThesisInputError) return { ok: false, message: await error.localized() };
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
    const locale = await requestLocale();
    // Todo se valida aquí, con el motivo exacto, antes de subir el
    // archivo: sin archivo, ticker inventado, de pago sin precio o
    // precio «1.000,50» no pueden fallar tras el viaje al motor.
    const file = formData.get('file');
    const fileCheck = validateThesisFile(file instanceof File ? file : null, undefined, locale);
    if (!fileCheck.ok) throw new AppError(fileCheck.error, 'INPUT', 422);
    const title = validateThesisTitle(String(formData.get('title') ?? ''), locale);
    if (!title.ok) throw new AppError(title.error, 'INPUT', 422);
    formData.set('title', title.value);
    const ticker = normalizeCommunityTicker(String(formData.get('ticker') ?? ''), locale);
    if (!ticker.ok) throw new AppError(ticker.error, 'INPUT', 422);
    if (ticker.value) formData.set('ticker', ticker.value);
    else formData.delete('ticker');
    const visibility = resolveVisibilityPrice(
      String(formData.get('visibility') ?? 'private'),
      String(formData.get('price_eur') ?? ''),
      { strictPrice: true, locale },
    );
    if (!visibility.ok) throw new AppError(visibility.error, 'INPUT', 422);
    if (visibility.value.visibility !== 'private'
        && String(formData.get('share_confirm') ?? '') !== '1') {
      throw new ThesisInputError('errors.thesisInput.confirm');
    }
    formData.delete('share_confirm');
    formData.set('visibility', visibility.value.visibility);
    formData.delete('price_eur');
    if (visibility.value.priceCents != null) {
      formData.set('price_cents', String(visibility.value.priceCents));
    } else {
      formData.delete('price_cents');
    }
    if (!String(formData.get('summary') ?? '').trim()) formData.delete('summary');
    await researchRequest(`${BASE}/upload`, { method: 'POST', body: formData, timeoutMs: 50_000 });
    return undefined;
  });
}

export async function uploadCommunityThesisVersion(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const locale = await requestLocale();
    const file = formData.get('file');
    const fileCheck = validateThesisFile(
      file instanceof File ? file : null,
      createTranslator(locale)('errors.thesisInput.chooseVersion'),
      locale,
    );
    if (!fileCheck.ok) throw new AppError(fileCheck.error, 'INPUT', 422);
    await researchRequest(
      `${BASE}/${pathId(id, 'tesis')}/version`,
      { method: 'POST', body: formData, timeoutMs: 50_000 },
    );
    return undefined;
  });
}

const post = (id: number, suffix: string) => () =>
  researchRequest(`${BASE}/${pathId(id, 'tesis')}${suffix}`, { method: 'POST' });

export async function adoptCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/adopt')(); return undefined; });
}

export async function syncCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => { await post(id, '/sync')(); return undefined; });
}

export async function unadoptCommunityThesis(id: number): Promise<CommunityThesisActionResult> {
  return run(async () => {
    await researchRequest(`${BASE}/${pathId(id, 'tesis')}/adopt`, { method: 'DELETE' });
    return undefined;
  });
}

export async function checkCommunityThesisCorrections(
  id: number,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const data = await researchRequest<{
      corrections_created: number;
      preview_only: boolean;
      corrections: CommunityThesisCorrection[];
    }>(`${BASE}/${pathId(id, 'tesis')}/corrections/check`, { method: 'POST' });
    if (data?.preview_only) return { correctionsPreview: data.corrections };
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
      `${BASE}/${pathId(id, 'tesis')}/checkout`, { method: 'POST' },
    );
    return data?.message ?? 'Pago preparado: todavía no se cobra nada.';
  });
}

export async function updateCommunityThesisVisibility(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const locale = await requestLocale();
    // Misma validación que al subir: antes «abc» viajaba como NaN y
    // el motor respondía que faltaba el precio que sí habías escrito.
    const visibility = resolveVisibilityPrice(
      String(formData.get('visibility') ?? 'private'),
      String(formData.get('price_eur') ?? ''),
      { locale },
    );
    if (!visibility.ok) throw new AppError(visibility.error, 'INPUT', 422);
    if (visibility.value.visibility !== 'private'
        && String(formData.get('share_confirm') ?? '') !== '1') {
      throw new ThesisInputError('errors.thesisInput.confirm');
    }
    await researchRequest(`${BASE}/${pathId(id, 'tesis')}/visibility`, {
      method: 'PATCH',
      body: jsonBody({
        visibility: visibility.value.visibility,
        price_cents: visibility.value.priceCents,
      }),
    });
    return undefined;
  });
}

/** Seguir/dejar de seguir al autor desde su tarjeta o comentario.
 * Antes solo se podía desde su perfil inversor, y si no lo había
 * abierto el enlace @autor caía en el 404 de perfil privado. El
 * backend sigue mandando: seguir exige perfil público (404 si lo
 * cerró) y dejar de seguir es idempotente aunque lo haya cerrado. */
export async function toggleCommunityAuthorFollow(
  username: string,
  following: boolean,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const name = String(username ?? '').trim().toLowerCase().replace(/^@/, '');
    if (!name) throw new AppError('Autor no disponible.', 'INPUT', 422);
    await researchRequest(
      `/api/community/profiles/${encodeURIComponent(name)}/follow`,
      { method: following ? 'DELETE' : 'POST', retryOnRateLimit: false },
    );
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

export type CommunityThesisCommentPage = {
  items: CommunityThesisComment[];
  total: number;
  offset: number;
  hasMore: boolean;
  nextOffset: number | null;
};

export async function getCommunityThesisComments(
  id: number,
  offset = 0,
): Promise<CommunityThesisCommentPage | null> {
  try {
    const safeOffset = Number.isSafeInteger(offset) && offset > 0 ? offset : 0;
    const suffix = safeOffset > 0 ? `?offset=${safeOffset}` : '';
    const data = await researchRequest<{
      items?: CommunityThesisComment[]; total?: number; offset?: number;
      has_more?: boolean; next_offset?: number | null;
    }>(
      `${BASE}/${pathId(id, 'tesis')}/comments${suffix}`, { timeoutMs: 8_000, retryOnTimeout: false },
    );
    return pageOf(data, safeOffset);
  } catch {
    return null;
  }
}

export async function commentCommunityThesis(
  id: number,
  formData: FormData,
): Promise<CommunityThesisActionResult> {
  return run(async () => {
    const body = String(formData.get('body') ?? '').trim();
    if (!body) throw new ThesisInputError('errors.thesisInput.comment');
    await researchRequest(`${BASE}/${pathId(id, 'tesis')}/comments`, {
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
      `${BASE}/${pathId(id, 'tesis')}/comments/${pathId(commentId, 'comentario')}`,
      { method: 'DELETE' },
    );
    return undefined;
  });
}

export async function getCommunityNotifications(): Promise<{
  items: CommunityNotification[];
  channels: { email: boolean; push: boolean };
  hasMore: boolean;
} | null> {
  try {
    const data = await researchRequest<{
      items?: CommunityNotification[];
      channels?: { email: boolean; push: boolean };
      has_more?: boolean;
    }>(`${BASE}/notifications`, { timeoutMs: 8_000, retryOnTimeout: false });
    return {
      items: Array.isArray(data?.items) ? data.items : [],
      channels: data?.channels ?? { email: false, push: false },
      // Sin has_more (backend anterior) no se afirma que no haya más:
      // la UI solo declara truncado cuando el backend lo confirma.
      hasMore: data?.has_more === true,
    };
  } catch {
    return null;
  }
}
