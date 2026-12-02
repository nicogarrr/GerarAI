import { APIError } from 'better-auth';

import {
    normalizeUsername,
    USERNAME_CHANGE_COOLDOWN_CODE,
    USERNAME_CHANGE_COOLDOWN_MS,
} from '@/lib/auth/username-policy';

/**
 * Hook update.before del usuario (fase 3): el cooldown duro del username.
 *
 * Solo actúa cuando la escritura lleva username. Reenviar el nombre actual
 * (normalizado) no es un cambio: no sella ni reinicia el cooldown. Si el
 * cambio es real y el sello tiene menos de 30 días, rechaza con
 * USERNAME_CHANGE_COOLDOWN (429); si procede, el sello viaja en la MISMA
 * escritura que el cambio: nunca queda un cambio sin cooldown registrado.
 *
 * Tipos sueltos a propósito: better-auth no exporta la forma exacta del
 * contexto del hook; la llamada real se prueba en el pipeline HTTP
 * (tests/unit/auth/username-plugin.test.ts) y las ramas aquí, unitarias.
 */
type UserUpdateData = { username?: unknown } & Record<string, unknown>;

type HookContext = {
    context?: {
        session?: { user?: { id?: string } } | null;
        adapter?: { findOne: (query: unknown) => Promise<unknown> };
    };
} | undefined;

export async function usernameUpdateBefore(userData: UserUpdateData | null | undefined, ctx: HookContext) {
    if (!userData || typeof userData.username !== 'string') return;
    const userId = ctx?.context?.session?.user?.id;
    // Sin sesión no hay cuenta que acotar (defensa; las vías reales la exigen).
    if (!userId) return;
    const current = await ctx?.context?.adapter?.findOne({
        model: 'user',
        where: [{ field: 'id', value: userId }],
    }) as { username?: unknown; usernameChangedAt?: unknown } | null | undefined;
    // Reenvío del mismo nombre (normalizado): no es un cambio.
    const currentUsername = typeof current?.username === 'string' ? normalizeUsername(current.username) : null;
    if (currentUsername !== null && currentUsername === normalizeUsername(userData.username)) return;
    const raw = current?.usernameChangedAt;
    const changedAt = raw instanceof Date ? raw : typeof raw === 'string' ? new Date(raw) : null;
    if (changedAt && !Number.isNaN(changedAt.getTime()) && Date.now() - changedAt.getTime() < USERNAME_CHANGE_COOLDOWN_MS) {
        throw new APIError(429, { code: USERNAME_CHANGE_COOLDOWN_CODE, message: USERNAME_CHANGE_COOLDOWN_CODE });
    }
    return { data: { ...userData, usernameChangedAt: new Date() } };
}
