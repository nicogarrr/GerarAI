'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';

export type ThesisShareState = {
  active: boolean;
  created_at: string | null;
  last_used_at: string | null;
};

export type ThesisShareCreate =
  | { ok: true; path: string }
  | { ok: false; message: string };

const GENERIC_ERROR = 'No se pudo completar la operación. Inténtalo de nuevo.';

async function safeMessage(error: unknown): Promise<string> {
  if (error instanceof AppError && error.statusCode < 500 && error.code !== 'EXTERNAL_API_ERROR') {
    // El motor responde en inglés («No published thesis for ticker»): se traduce en la frontera de la UI.
    const detail = error.message;
    return detail ? await backendMessageForRequest(detail) : GENERIC_ERROR;
  }
  return GENERIC_ERROR;
}

const path = (ticker: string, suffix = '') =>
  `/api/thesis/${encodeURIComponent(ticker.toUpperCase())}/share${suffix}`;

export async function getThesisShareState(ticker: string): Promise<ThesisShareState | null> {
  try {
    const state = await researchRequest<ThesisShareState | null>(path(ticker), { timeoutMs: 8_000 });
    return typeof state?.active === 'boolean' ? state : null;
  } catch {
    return null;
  }
}

export async function createThesisShareLink(ticker: string): Promise<ThesisShareCreate> {
  await requireAuthenticatedUser();
  const normalized = ticker.toUpperCase();
  try {
    const data = await researchRequest<{ path: string }>(path(normalized), { method: 'POST' });
    // CT-01: el boton vive en la ficha; la ruta historica redirige a ella.
    revalidatePath(`/research/${normalized}`);
    revalidatePath(`/research/${normalized}/tesis`);
    return { ok: true, path: data.path };
  } catch (error) {
    return { ok: false, message: await safeMessage(error) };
  }
}

export async function revokeThesisShareLinks(ticker: string): Promise<ThesisShareCreate> {
  await requireAuthenticatedUser();
  const normalized = ticker.toUpperCase();
  try {
    await researchRequest<{ revoked: number }>(path(normalized), { method: 'DELETE' });
    // CT-01: el boton vive en la ficha; la ruta historica redirige a ella.
    revalidatePath(`/research/${normalized}`);
    revalidatePath(`/research/${normalized}/tesis`);
    return { ok: true, path: '' };
  } catch (error) {
    return { ok: false, message: await safeMessage(error) };
  }
}
