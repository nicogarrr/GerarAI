'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';
import type { ManualNetWorthKind } from '@/lib/portfolio/manual-net-worth';

export type ManualNetWorth = components['schemas']['ManualNetWorthOut'];
export type ManualNetWorthItemOut = components['schemas']['ManualNetWorthItemOut'];

export type ManualNetWorthInput = {
  kind: ManualNetWorthKind;
  label: string;
  currency: string;
  amount: number;
  quantity?: number | null;
  symbol?: string | null;
  asOf?: string | null;
};

export type ManualNetWorthResult =
  | { ok: true; item: ManualNetWorthItemOut }
  | { ok: false; message: string };

/**
 * Patrimonio fuera de la cartera declarado a mano (deuda, inmuebles, cripto).
 * Sin verificar y sin precio en vivo: el backend lo etiqueta manual y la UI
 * lo pinta con su fecha, fuera del valor y la rentabilidad de la cartera.
 */
export async function getManualNetWorth(): Promise<ManualNetWorth> {
  await requireAuthenticatedUser();
  return researchRequest<ManualNetWorth>('/api/portfolio/net-worth-manual', {
    cache: 'no-store',
  });
}

function body(input: ManualNetWorthInput) {
  return jsonBody({
    kind: input.kind,
    label: input.label,
    currency: input.currency,
    amount: input.amount,
    quantity: input.kind === 'crypto' ? (input.quantity ?? null) : null,
    symbol: input.kind === 'crypto' ? (input.symbol ?? null) : null,
    as_of: input.asOf ?? null,
  });
}

async function save(
  path: string,
  method: 'POST' | 'PUT',
  input: ManualNetWorthInput,
): Promise<ManualNetWorthResult> {
  if (!Number.isFinite(input.amount) || input.amount < 0) {
    return { ok: false, message: 'El importe declarado debe ser un número mayor o igual que cero.' };
  }
  try {
    await requireAuthenticatedUser();
    const item = await researchRequest<ManualNetWorthItemOut>(path, {
      method,
      body: body(input),
    });
    revalidatePath('/portfolio');
    return { ok: true, item };
  } catch (error) {
    return {
      ok: false,
      message:
        error instanceof Error && error.message
          ? error.message
          : 'No se pudo guardar la partida manual.',
    };
  }
}

export async function createManualNetWorthItem(
  input: ManualNetWorthInput,
): Promise<ManualNetWorthResult> {
  return save('/api/portfolio/net-worth-manual', 'POST', input);
}

export async function updateManualNetWorthItem(
  id: number,
  input: ManualNetWorthInput,
): Promise<ManualNetWorthResult> {
  return save(`/api/portfolio/net-worth-manual/${id}`, 'PUT', input);
}

export async function deleteManualNetWorthItem(
  id: number,
): Promise<{ ok: true } | { ok: false; message: string }> {
  try {
    await requireAuthenticatedUser();
    await researchRequest(`/api/portfolio/net-worth-manual/${id}`, { method: 'DELETE' });
    revalidatePath('/portfolio');
    return { ok: true };
  } catch (error) {
    return {
      ok: false,
      message:
        error instanceof Error && error.message
          ? error.message
          : 'No se pudo borrar la partida manual.',
    };
  }
}
