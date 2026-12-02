/**
 * Duplicate-key de Mongo del índice del username => contrato del plugin
 * (400 USERNAME_IS_ALREADY_TAKEN), nunca un 500 genérico. La carrera de dos
 * escrituras simultáneas la gana una; el que pierde ve el mismo error que si
 * hubiera llegado después. Pipeline real probado sobre createAuthInstance con
 * un adaptador que falla como Mongo.
 */
import { describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import {
    asUsernameTaken,
    isUsernameDuplicateKey,
    USERNAME_TAKEN_CODE,
    withUsernameDuplicateKey,
} from '@/lib/auth/username-duplicate-key';
import { createAuthInstance } from '@/lib/better-auth/auth';

const DUPLICATE_USERNAME = { code: 11000, keyPattern: { username: 1 }, keyValue: { username: 'inversor_1' } };

describe('isUsernameDuplicateKey', () => {
    it('reconoce el 11000 del índice del username por keyPattern y por mensaje', () => {
        expect(isUsernameDuplicateKey(DUPLICATE_USERNAME)).toBe(true);
        expect(isUsernameDuplicateKey({ code: 11000, message: 'E11000 duplicate key error collection: gerarai.user index: user_username_unique dup key' })).toBe(true);
    });

    it('no reinterpreta otros errores ni otros índices', () => {
        expect(isUsernameDuplicateKey({ code: 11000, keyPattern: { email: 1 } })).toBe(false);
        // El 11000 del índice del email (mensaje parecido, sin keyPattern) NO
        // es del username: mata al mutante que afloja el includes a 'user_'.
        expect(isUsernameDuplicateKey({ code: 11000, message: 'E11000 duplicate key error collection: gerarai.user index: user_email_unique dup key' })).toBe(false);
        expect(isUsernameDuplicateKey({ code: 11000 })).toBe(false);
        expect(isUsernameDuplicateKey({ message: 'user_username_unique sin código' })).toBe(false);
        expect(isUsernameDuplicateKey(null)).toBe(false);
        expect(isUsernameDuplicateKey(new Error('red caída'))).toBe(false);
    });
});

describe('asUsernameTaken', () => {
    it('convierte el duplicate-key en APIError 400 con el código del plugin', () => {
        const mapped = asUsernameTaken(DUPLICATE_USERNAME) as { status: number; body: { code: string } };
        expect(mapped.status).toBe(400);
        expect(mapped.body.code).toBe(USERNAME_TAKEN_CODE);
    });

    it('deja pasar cualquier otro error con la misma referencia', () => {
        const otro = new Error('otro');
        expect(asUsernameTaken(otro)).toBe(otro);
    });
});

describe('withUsernameDuplicateKey (envoltorio del adaptador)', () => {
    function fakeAdapter(fallo: unknown, conUpdate = true) {
        const adapter: Record<string, unknown> = {
            create: async () => { throw fallo; },
            delete: async () => { throw fallo; },
        };
        if (conUpdate) adapter.update = async () => { throw fallo; };
        return adapter;
    }
    const factoryOf = (adapter: Record<string, unknown>) => (() => adapter) as never;

    it('create y update relanzan el duplicate-key como USERNAME_IS_ALREADY_TAKEN', async () => {
        const adapter = withUsernameDuplicateKey(factoryOf(fakeAdapter(DUPLICATE_USERNAME)))(undefined as never) as Record<string, () => Promise<unknown>>;
        await expect(adapter.create()).rejects.toMatchObject({ status: 400, body: { code: USERNAME_TAKEN_CODE } });
        await expect(adapter.update()).rejects.toMatchObject({ status: 400, body: { code: USERNAME_TAKEN_CODE } });
    });

    it('otros métodos no se envuelven y otros errores pasan intactos', async () => {
        const redCaida = new Error('red caída');
        const adapter = withUsernameDuplicateKey(factoryOf(fakeAdapter(redCaida)))(undefined as never) as Record<string, () => Promise<unknown>>;
        await expect(adapter.create()).rejects.toBe(redCaida);
        // delete no se envuelve: un 11000 ahí no se reinterpreta
        const con11000 = withUsernameDuplicateKey(factoryOf(fakeAdapter(DUPLICATE_USERNAME)))(undefined as never) as Record<string, () => Promise<unknown>>;
        await expect(con11000.delete()).rejects.toBe(DUPLICATE_USERNAME);
    });

    it('un adaptador sin update no rompe el envoltorio', () => {
        const adapter = withUsernameDuplicateKey(factoryOf(fakeAdapter(DUPLICATE_USERNAME, false)))(undefined as never) as Record<string, unknown>;
        expect(typeof adapter.create).toBe('function');
        expect(adapter.update).toBeUndefined();
    });
});

describe('pipeline HTTP: el perdedor de la carrera recibe el contrato del plugin', () => {
    it('alta cuyo insert choca con el índice => 400 USERNAME_IS_ALREADY_TAKEN, no 500', async () => {
        const records: Record<string, Array<Record<string, unknown>>> = { user: [], session: [], account: [], verification: [], rateLimit: [] };
        const base = memoryAdapter(records);
        const racingAdapter = ((options: unknown) => {
            const adapter = (base as (o: unknown) => Record<string, unknown>)(options);
            adapter.create = async () => { throw DUPLICATE_USERNAME; };
            // El adaptador de memoria soporta transacciones con un clon
            // interno; el de Mongo NO (sin transaction: la vía real es el
            // create envuelto). Forzamos la transacción por el adaptador
            // parcheado para probar esa vía real.
            adapter.transaction = async (cb: (a: unknown) => Promise<unknown>) => cb(adapter);
            return adapter;
        }) as never;
        const auth = createAuthInstance(racingAdapter);
        const response = await auth.handler(new Request('http://localhost:3000/api/auth/sign-up/email', {
            method: 'POST',
            headers: { 'content-type': 'application/json', origin: 'http://localhost:3000' },
            body: JSON.stringify({ name: 'New user', email: 'new@example.test', password: 'test-password-123', username: 'inversor_1', acceptTerms: true }),
        }));
        expect(response.status).toBe(400);
        expect((await response.json()).code).toBe(USERNAME_TAKEN_CODE);
    });
});
