import { normalizeUsername } from '@/lib/auth/username-policy';

/**
 * Hook update.before del usuario: sella cuándo cambió el username.
 *
 * Solo actúa cuando la escritura lleva username. Reenviar el nombre actual
 * (normalizado) no es un cambio y no resella. Un cambio real se permite
 * siempre que el nombre esté libre (la unicidad la cierra el índice único)
 * y el sello usernameChangedAt viaja en la MISMA escritura que el cambio.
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
    }) as { username?: unknown } | null | undefined;
    // Reenvío del mismo nombre (normalizado): no es un cambio.
    const currentUsername = typeof current?.username === 'string' ? normalizeUsername(current.username) : null;
    if (currentUsername !== null && currentUsername === normalizeUsername(userData.username)) return;
    return { data: { ...userData, usernameChangedAt: new Date() } };
}
