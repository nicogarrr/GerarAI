'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { components } from '@/lib/research/openapi.generated';

export type SharedList = components['schemas']['SharedListOut'];
// Solo la creación devuelve el token en claro (una vez); las lecturas no.
export type CreatedSharedList = components['schemas']['CreatedSharedListOut'];
export type FinancialGoal = components['schemas']['GoalOut'];

type Result<T> = { ok: true; data: T } | { ok: false; message?: string; status?: number };

async function run<T>(task: () => Promise<T>): Promise<Result<T>> {
  try {
    await requireAuthenticatedUser();
    return { ok: true, data: await task() };
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 401) return { ok: false, status: 401 };
    // El motivo del motor viaja al usuario: compartir sin símbolos,
    // sin valores en cartera o con 50 listas activas no es un
    // «no disponible» genérico que no dice qué cambiar.
    if (error instanceof AppError && error.statusCode >= 400 && error.statusCode < 500 && error.code !== 'EXTERNAL_API_ERROR') {
      return { ok: false, status: error.statusCode, message: await backendMessageForRequest(error.message) };
    }
    return { ok: false };
  }
}

export async function createSharedList(input: {
  kind: 'watchlist' | 'model';
  title: string;
  description: string;
  visibility: 'link' | 'community';
}) {
  if (!input.title.trim()) {
    return { ok: false as const, message: 'Escribe un título para la lista que vas a compartir.' };
  }
  return run(() => researchRequest<CreatedSharedList>('/api/community/lists', {
    // El título viaja recortado: «  Mi lista  » no se guarda con huecos.
    method: 'POST',
    body: jsonBody({ ...input, title: input.title.trim(), description: input.description.trim() }),
    retryOnRateLimit: false,
  }));
}

export async function getMySharedLists() {
  return run(async () => {
    const data = await researchRequest<{ lists: SharedList[] }>(
      '/api/community/lists/mine', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.lists)) throw new Error('shared lists');
    return data.lists;
  });
}

export async function getCommunityLists() {
  return run(async () => {
    const data = await researchRequest<{ lists: SharedList[] }>(
      '/api/community/lists/community', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.lists)) throw new Error('community lists');
    return data.lists;
  });
}

export async function revokeSharedList(id: number) {
  return run(() => researchRequest(`/api/community/lists/${id}/revoke`, {
    method: 'POST',
  }));
}

export async function copySharedList(token: string) {
  return run(async () => {
    if (typeof token !== 'string' || !/^gls_[A-Za-z0-9_-]{1,76}$/.test(token)) {
      throw new AppError('404', 'INPUT', 404);
    }
    const data = await researchRequest<{ added: number; already: number; title: string }>(
      `/api/community/lists/by-token/${encodeURIComponent(token)}/copy`,
      { method: 'POST', retryOnRateLimit: false });
    if (
      !Number.isSafeInteger(data?.added) || data.added < 0
      || !Number.isSafeInteger(data?.already) || data.already < 0
    ) throw new Error('shared list copy');
    return data;
  });
}

/** Copia una lista de la biblioteca de Comunidad a tu watchlist.
 * Idempotente en el motor: los símbolos que ya sigues no duplican. */
export async function copyCommunityList(id: number) {
  return run(async () => {
    if (!Number.isSafeInteger(id) || id < 1 || id > 2_147_483_647) {
      throw new AppError('404', 'INPUT', 404);
    }
    const data = await researchRequest<{ added: number; already: number; title: string }>(
      `/api/community/lists/${id}/copy`,
      { method: 'POST', retryOnRateLimit: false });
    if (
      !Number.isSafeInteger(data?.added) || data.added < 0
      || !Number.isSafeInteger(data?.already) || data.already < 0
    ) throw new Error('community list copy');
    return data;
  });
}

export async function getFinancialGoals() {
  return run(async () => {
    const data = await researchRequest<{ goals: FinancialGoal[] }>(
      '/api/community/goals', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.goals)) throw new Error('goals');
    return data.goals;
  });
}

export async function createFinancialGoal(input: {
  title: string;
  target_amount: number;
  current_amount: number;
  target_date: string | null;
}) {
  return run(() => researchRequest<FinancialGoal>('/api/community/goals', {
    method: 'POST',
    body: jsonBody({ ...input, currency: 'EUR' }),
    retryOnRateLimit: false,
  }));
}

export async function updateFinancialGoal(id: number, currentAmount: number) {
  return run(() => researchRequest<FinancialGoal>(`/api/community/goals/${id}`, {
    method: 'PATCH', body: jsonBody({ current_amount: currentAmount }),
  }));
}

export async function deleteFinancialGoal(id: number) {
  return run(() => researchRequest(`/api/community/goals/${id}`, {
    method: 'DELETE',
  }));
}

export async function getMonthlyReport(month: string) {
  return run(() => researchRequest<{ month: string; markdown: string }>(
    `/api/community/monthly-report?month=${encodeURIComponent(month)}`,
    { fast: true, retryOnTimeout: false }));
}
