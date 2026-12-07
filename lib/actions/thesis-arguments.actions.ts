'use server';

import { revalidatePath } from 'next/cache';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { coerceArguments, type ThesisArgument, type ThesisArgumentInput } from '@/lib/research/thesis-arguments';
import { getSafeErrorMessage } from '@/lib/types/errors';

/** Resultado como valor: un Server Action en producción oculta el mensaje de las excepciones
 *  y el 422 del backend explica qué dato falta. */
export type ThesisArgumentsResult = { ok: true; items: ThesisArgument[] } | { ok: false; error: string };

const base = (ticker: string) => `/api/companies/${encodeURIComponent(ticker.toUpperCase())}/thesis-arguments`;

async function reload(ticker: string): Promise<ThesisArgumentsResult> {
  const result = await researchRequest<{ arguments: unknown }>(base(ticker));
  revalidatePath(`/research/${ticker.toUpperCase()}`);
  return { ok: true, items: coerceArguments(result?.arguments) };
}

async function run(ticker: string, call: () => Promise<unknown>): Promise<ThesisArgumentsResult> {
  await requireAuthenticatedUser();
  try {
    await call();
    return await reload(ticker);
  } catch (error) {
    return { ok: false, error: getSafeErrorMessage(error) || 'No se pudo guardar el argumento.' };
  }
}

export async function listThesisArguments(ticker: string): Promise<ThesisArgumentsResult> {
  await requireAuthenticatedUser();
  try {
    const result = await researchRequest<{ arguments: unknown }>(base(ticker));
    return { ok: true, items: coerceArguments(result?.arguments) };
  } catch (error) {
    return { ok: false, error: getSafeErrorMessage(error) || 'No se pudieron cargar los argumentos.' };
  }
}

export async function createThesisArgument(ticker: string, input: ThesisArgumentInput) {
  return run(ticker, () => researchRequest(base(ticker), { method: 'POST', body: JSON.stringify(input) }));
}

export async function updateThesisArgument(ticker: string, id: number, input: ThesisArgumentInput) {
  return run(ticker, () => researchRequest(`${base(ticker)}/${id}`, { method: 'PUT', body: JSON.stringify(input) }));
}

export async function deleteThesisArgument(ticker: string, id: number) {
  return run(ticker, () => researchRequest(`${base(ticker)}/${id}`, { method: 'DELETE' }));
}
