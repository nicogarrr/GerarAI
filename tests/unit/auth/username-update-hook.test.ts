import { describe, expect, it, vi } from 'vitest';

import { usernameUpdateBefore } from '@/lib/auth/username-update-hook';
import { USERNAME_CHANGE_COOLDOWN_CODE, USERNAME_CHANGE_COOLDOWN_MS } from '@/lib/auth/username-policy';

const DAY = 24 * 60 * 60 * 1000;

function ctx(user: Record<string, unknown> | null, userId: string | null = 'u1') {
    const findOne = vi.fn(async () => user);
    return {
        findOne,
        ctx: {
            context: {
                session: userId === null ? null : { user: { id: userId } },
                adapter: { findOne },
            },
        },
    };
}

describe('hook update.before del username', () => {
    it('sin username en la escritura: no actúa ni consulta', async () => {
        const { ctx: c, findOne } = ctx({ username: 'actual' });
        await expect(usernameUpdateBefore({ name: 'Otro dato' }, c)).resolves.toBeUndefined();
        await expect(usernameUpdateBefore(null, c)).resolves.toBeUndefined();
        expect(findOne).not.toHaveBeenCalled();
    });

    it('sin userId en sesión: no actúa ni consulta (defensa)', async () => {
        const { ctx: c, findOne } = ctx({ username: 'actual' }, null);
        await expect(usernameUpdateBefore({ username: 'nuevo' }, c)).resolves.toBeUndefined();
        expect(findOne).not.toHaveBeenCalled();
    });

    it('reenvío del mismo nombre (otras mayúsculas y espacios): no sella ni exige cooldown', async () => {
        const { ctx: c } = ctx({ username: 'inversor_1', usernameChangedAt: new Date() });
        await expect(usernameUpdateBefore({ username: '  INVERSOR_1 ' }, c)).resolves.toBeUndefined();
    });

    it('primera elección (cuenta antigua sin username): sella y deja pasar', async () => {
        const { ctx: c } = ctx({});
        const result = await usernameUpdateBefore({ username: 'primer_nombre' }, c);
        expect(result).toEqual({ data: { username: 'primer_nombre', usernameChangedAt: expect.any(Date) } });
    });

    it('cambio real dentro de los 30 días: APIError 429 con el código estable', async () => {
        const { ctx: c } = ctx({ username: 'viejo', usernameChangedAt: new Date(Date.now() - 10 * DAY) });
        await expect(usernameUpdateBefore({ username: 'nuevo' }, c)).rejects.toMatchObject({
            status: 429,
            body: { code: USERNAME_CHANGE_COOLDOWN_CODE },
        });
    });

    it('cambio real con sello como string de más de 30 días: sella en la misma escritura', async () => {
        const { ctx: c } = ctx({ username: 'viejo', usernameChangedAt: new Date(Date.now() - USERNAME_CHANGE_COOLDOWN_MS - DAY).toISOString() });
        const result = await usernameUpdateBefore({ username: 'nuevo', otro: 1 }, c);
        expect(result).toEqual({ data: { username: 'nuevo', otro: 1, usernameChangedAt: expect.any(Date) } });
    });

    it('sello corrupto (fecha inválida): no bloquea, sella de nuevo', async () => {
        const { ctx: c } = ctx({ username: 'viejo', usernameChangedAt: 'no-es-fecha' });
        await expect(usernameUpdateBefore({ username: 'nuevo' }, c)).resolves.toEqual({
            data: { username: 'nuevo', usernameChangedAt: expect.any(Date) },
        });
    });

    it('usuario no encontrado: deja pasar y sella (defensa)', async () => {
        const { ctx: c } = ctx(null);
        await expect(usernameUpdateBefore({ username: 'nuevo' }, c)).resolves.toEqual({
            data: { username: 'nuevo', usernameChangedAt: expect.any(Date) },
        });
    });
});
