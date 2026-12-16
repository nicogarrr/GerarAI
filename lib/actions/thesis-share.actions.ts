'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { researchRequest } from '@/lib/research/client';
import { ThesisInputError, checkedTicker } from '@/lib/research/thesis-social-input';
import { AppError } from '@/lib/types/errors';

export type ThesisShareState = {
  active: boolean;
  created_at: string | null;
  last_used_at: string | null;
};

export type ThesisShareCreate =
  | { ok: true; path: string }
  | { ok: false; message: string; uncertain?: boolean };

const GENERIC_ERROR = 'No se pudo completar la operación. Inténtalo de nuevo.';

const uncertain = { ok: false, message: GENERIC_ERROR, uncertain: true } as const;

async function writeFailure(error: unknown): Promise<ThesisShareCreate> {
  if (error instanceof ThesisInputError) return { ok: false, message: await error.localized() };
  if (
    error instanceof AppError && error.statusCode >= 400 && error.statusCode < 500
    && error.statusCode !== 408 && error.code !== 'EXTERNAL_API_ERROR'
  ) {
    // Un rechazo de negocio sí confirma que no se ha completado la operación.
    const detail = error.message;
    const message = detail ? await backendMessageForRequest(detail) : GENERIC_ERROR;
    return { ok: false, message };
  }
  return uncertain;
}

const path = (normalized: string) => `/api/thesis/${encodeURIComponent(normalized)}/share`;

export async function getThesisShareState(ticker: string): Promise<ThesisShareState | null> {
  try {
    const state = await researchRequest<ThesisShareState | null>(path(checkedTicker(ticker)), { timeoutMs: 8_000 });
    return typeof state?.active === 'boolean' ? state : null;
  } catch {
    return null;
  }
}

export async function createThesisShareLink(ticker: string): Promise<ThesisShareCreate> {
  await requireAuthenticatedUser();
  try {
    const normalized = checkedTicker(ticker);
    const data = await researchRequest<{ path: string }>(path(normalized), { method: 'POST' });
    // CT-01: el boton vive en la ficha; la ruta historica redirige a ella.
    revalidatePath(`/research/${normalized}`);
    revalidatePath(`/research/${normalized}/tesis`);
    if (typeof data?.path !== 'string' || !/^\/t\/gts_[A-Za-z0-9_-]{1,76}$/.test(data.path)) return uncertain;
    return { ok: true, path: data.path };
  } catch (error) {
    return writeFailure(error);
  }
}

export async function revokeThesisShareLinks(ticker: string): Promise<ThesisShareCreate> {
  await requireAuthenticatedUser();
  try {
    const normalized = checkedTicker(ticker);
    const data = await researchRequest<{ revoked: number }>(path(normalized), { method: 'DELETE' });
    // CT-01: el boton vive en la ficha; la ruta historica redirige a ella.
    revalidatePath(`/research/${normalized}`);
    revalidatePath(`/research/${normalized}/tesis`);
    if (!Number.isSafeInteger(data?.revoked) || data.revoked < 0) return uncertain;
    return { ok: true, path: '' };
  } catch (error) {
    return writeFailure(error);
  }
}
