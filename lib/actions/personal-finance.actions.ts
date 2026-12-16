'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import {
    entryPayload,
    isValidDateString,
    normalizePersonalFinance,
    settingsPayload,
    validateEntry,
    validateSettings,
    type EntryInput,
    type PersonalFinanceData,
    type SettingsInput,
} from '@/lib/plan/personal-finance';

/**
 * Gastos y ahorro — contrato backend (frente paralelo):
 *   GET    /api/plan/personal-finance?from&to
 *   PUT    /api/plan/personal-finance/settings
 *   POST   /api/plan/personal-finance/entries
 *   PATCH  /api/plan/personal-finance/entries/{id}
 *   DELETE /api/plan/personal-finance/entries/{id}
 *
 * Los fallos viajan como dato ({ok:false}): un Server Action en producción
 * oculta el mensaje de las excepciones y la UI necesita enseñar el error
 * junto al formulario, no una pantalla de error.
 */

const BASE = '/api/plan/personal-finance';

export type PersonalFinanceResult =
    | { ok: true; data: PersonalFinanceData }
    | { ok: false };

export type PersonalFinanceMutationResult = { ok: true } | { ok: false; field?: string };

export async function getPersonalFinance(from: string, to: string): Promise<PersonalFinanceResult> {
    await requireAuthenticatedUser();
    if (!isValidDateString(from) || !isValidDateString(to) || from > to) return { ok: false };
    try {
        const raw = await researchRequest<unknown>(
            `${BASE}?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`,
        );
        return { ok: true, data: normalizePersonalFinance(raw) };
    } catch {
        return { ok: false };
    }
}

export async function savePersonalFinanceSettings(
    input: SettingsInput,
): Promise<PersonalFinanceMutationResult> {
    await requireAuthenticatedUser();
    const field = validateSettings(input);
    if (field) return { ok: false, field };
    try {
        await researchRequest(`${BASE}/settings`, {
            method: 'PUT',
            body: JSON.stringify(settingsPayload(input)),
        });
    } catch {
        return { ok: false };
    }
    revalidatePath('/plan');
    return { ok: true };
}

export async function createPersonalFinanceEntry(
    input: EntryInput,
): Promise<PersonalFinanceMutationResult> {
    await requireAuthenticatedUser();
    const field = validateEntry(input);
    if (field) return { ok: false, field };
    try {
        await researchRequest(`${BASE}/entries`, {
            method: 'POST',
            body: JSON.stringify(entryPayload(input)),
        });
    } catch {
        return { ok: false };
    }
    revalidatePath('/plan');
    return { ok: true };
}

export async function updatePersonalFinanceEntry(
    id: string,
    input: EntryInput,
): Promise<PersonalFinanceMutationResult> {
    await requireAuthenticatedUser();
    if (!id || id.length > 80) return { ok: false };
    const field = validateEntry(input);
    if (field) return { ok: false, field };
    try {
        await researchRequest(`${BASE}/entries/${encodeURIComponent(id)}`, {
            method: 'PATCH',
            body: JSON.stringify(entryPayload(input)),
        });
    } catch {
        return { ok: false };
    }
    revalidatePath('/plan');
    return { ok: true };
}

export async function deletePersonalFinanceEntry(
    id: string,
): Promise<PersonalFinanceMutationResult> {
    await requireAuthenticatedUser();
    if (!id || id.length > 80) return { ok: false };
    try {
        await researchRequest(`${BASE}/entries/${encodeURIComponent(id)}`, { method: 'DELETE' });
    } catch {
        return { ok: false };
    }
    revalidatePath('/plan');
    return { ok: true };
}
