import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import { createAuthInstance } from '@/lib/better-auth/auth';

const input = { name: 'New user', email: 'new@example.test', password: 'test-password-123', acceptTerms: true };
let records: Record<string, Array<Record<string, unknown>>>;
let auth: ReturnType<typeof createAuthInstance>;

async function request(path: string, body: unknown, cookie?: string) {
    return auth.handler(new Request(`http://localhost:3000/api/auth${path}`, {
        method: 'POST', headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', ...(cookie ? { cookie } : {}) },
        body: JSON.stringify(body),
    }));
}

async function signUp(body: Record<string, unknown>) {
    const response = await request('/sign-up/email', body);
    return { response, body: await response.json() };
}

beforeEach(() => {
    records = { user: [], session: [], account: [], verification: [], rateLimit: [] };
    auth = createAuthInstance(memoryAdapter(records));
    vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('username en el alta (pipeline HTTP real de better-auth)', () => {
    it('alta con username válido: se guarda normalizado y el login sigue igual', async () => {
        const { response } = await signUp({ ...input, username: 'Nico_Inversor' });
        expect(response.status).toBe(200);
        expect(records.user[0].username).toBe('nico_inversor');

        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        expect(login.status).toBe(200);
    });

    it('el alta con username sella usernameChangedAt (el cooldown corre desde el alta)', async () => {
        const before = Date.now();
        await signUp({ ...input, username: 'inversor_1' });
        expect(new Date(records.user[0].usernameChangedAt as string).getTime()).toBeGreaterThanOrEqual(before);
    });

    it('el alta sin username (cuenta antigua) no sella usernameChangedAt', async () => {
        await signUp(input);
        expect(records.user[0].usernameChangedAt).toBeUndefined();
    });

    it.each(['ab', 'con espacios', 'pepe@correo.com', 'admin', 'x'.repeat(21)])('username inválido %j: 400 sin crear usuario', async (username) => {
        const { response } = await signUp({ ...input, username });
        expect(response.status).toBe(400);
        expect(records.user).toHaveLength(0);
    });

    it('username duplicado (distintas mayúsculas): el segundo alta recibe USERNAME_IS_ALREADY_TAKEN', async () => {
        await signUp({ ...input, username: 'inversor_1' });
        const { response, body } = await signUp({ ...input, email: 'otro@example.test', username: 'INVERSOR_1' });
        expect(response.status).toBe(400);
        expect(body.code).toBe('USERNAME_IS_ALREADY_TAKEN');
        expect(records.user).toHaveLength(1);
    });

    it('cuenta antigua: alta sin username sigue funcionando y el login no cambia', async () => {
        const { response } = await signUp(input);
        expect(response.status).toBe(200);
        expect(records.user[0].username).toBeUndefined();

        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        expect(login.status).toBe(200);
    });

    it('el cliente no puede inyectar usernameChangedAt en el alta (input:false)', async () => {
        const { response } = await signUp({ ...input, username: 'inversor_1', usernameChangedAt: 'forged' });
        expect(response.status).toBe(400);
        expect(records.user).toHaveLength(0);
    });
});

describe('elegir username después (cuentas antiguas) vía /update-user', () => {
    async function signUpOldAccountAndSession() {
        await signUp(input);
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        return login.headers.get('set-cookie') ?? '';
    }

    it('primera elección: válido se guarda; inválido se rechaza', async () => {
        const cookie = await signUpOldAccountAndSession();
        const bad = await request('/update-user', { username: 'con espacios' }, cookie);
        expect(bad.status).toBe(400);
        expect(records.user[0].username).toBeUndefined();

        const good = await request('/update-user', { username: 'primer_nombre' }, cookie);
        expect(good.status).toBe(200);
        expect(records.user[0].username).toBe('primer_nombre');
    });

    it('cooldown duro: cambiar el nombre antes de 30 días desde el alta recibe USERNAME_CHANGE_COOLDOWN', async () => {
        await signUp({ ...input, username: 'inversor_1' });
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';

        const response = await request('/update-user', { username: 'otro_nombre' }, cookie);
        expect(response.status).toBe(429);
        expect((await response.json()).code).toBe('USERNAME_CHANGE_COOLDOWN');
        expect(records.user[0].username).toBe('inversor_1');
    });

    it('pasado el cooldown el cambio se permite y se resella en la misma escritura', async () => {
        await signUp({ ...input, username: 'inversor_1' });
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';
        records.user[0].usernameChangedAt = new Date(Date.now() - 31 * 24 * 60 * 60 * 1000);
        const antes = Date.now();

        const response = await request('/update-user', { username: 'nombre_nuevo' }, cookie);
        expect(response.status).toBe(200);
        expect(records.user[0].username).toBe('nombre_nuevo');
        expect(new Date(records.user[0].usernameChangedAt as string).getTime()).toBeGreaterThanOrEqual(antes);
    });

    it('reenviar el mismo nombre (otras mayúsculas): 200 sin resellar ni exigir cooldown', async () => {
        await signUp({ ...input, username: 'inversor_1' });
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';
        const sello = records.user[0].usernameChangedAt;

        const response = await request('/update-user', { username: 'INVERSOR_1' }, cookie);
        expect(response.status).toBe(200);
        expect(records.user[0].username).toBe('inversor_1');
        expect(records.user[0].usernameChangedAt).toEqual(sello);
    });

    it('una actualización sin username no toca el sello ni exige cooldown', async () => {
        await signUp({ ...input, username: 'inversor_1' });
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';
        const sello = records.user[0].usernameChangedAt;

        const response = await request('/update-user', { name: 'Nico Iglesias' }, cookie);
        expect(response.status).toBe(200);
        expect(records.user[0].usernameChangedAt).toEqual(sello);
    });

    it('nombre ya en uso por otra cuenta: USERNAME_IS_ALREADY_TAKEN', async () => {
        await signUp({ ...input, username: 'ocupado' });
        const login = await request('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';
        // Cooldown del alta ya cumplido: lo que se prueba es la unicidad.
        records.user[0].usernameChangedAt = new Date(Date.now() - 31 * 24 * 60 * 60 * 1000);
        await signUp({ ...input, email: 'otro@example.test', username: 'otro_nombre' });

        const response = await request('/update-user', { username: 'otro_nombre' }, cookie);
        expect(response.status).toBe(400);
        expect((await response.json()).code).toBe('USERNAME_IS_ALREADY_TAKEN');
    });
});
