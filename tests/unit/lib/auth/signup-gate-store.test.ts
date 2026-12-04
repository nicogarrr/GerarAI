import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    connect: vi.fn(),
    settingFind: vi.fn(), settingUpdate: vi.fn(),
    counterUpdate: vi.fn(), counterArgs: vi.fn(), counterRelease: vi.fn(), tokenCreate: vi.fn(), attemptExists: vi.fn(),
}));
vi.mock('@/database/mongoose', () => ({ connectToDatabase: m.connect }));
vi.mock('@/database/models/signup-gate.model', () => ({
    SignupGateSetting: { findOne: () => ({ lean: m.settingFind }), updateOne: m.settingUpdate },
    SignupCounter: { findOneAndUpdate: (...a: unknown[]) => { m.counterArgs(...a); return { lean: m.counterUpdate }; }, updateOne: m.counterRelease },
    SignupFormToken: { create: m.tokenCreate },
    SignupAttempt: { exists: m.attemptExists, create: vi.fn(), updateOne: vi.fn() },
}));

import {
    consumeFormToken, incrementCounter, releaseCounter, mailboxAlreadyUsed, readSwitchMode, resetSwitchCache, writeSwitchMode,
} from '@/lib/auth/signup-gate-store';

beforeEach(() => {
    vi.clearAllMocks();
    resetSwitchCache();
    m.connect.mockResolvedValue({});
});

describe('kill switch (store)', () => {
    it('error de lectura -> null (la puerta lo trata como pending)', async () => {
        m.settingFind.mockRejectedValue(new Error('mongo caido'));
        expect(await readSwitchMode(0)).toBeNull();
        m.connect.mockRejectedValue(new Error('sin conexion'));
        expect(await readSwitchMode(0)).toBeNull();
    });
    it('documento en pending -> pending; sin documento -> auto', async () => {
        m.settingFind.mockResolvedValue({ mode: 'pending' });
        expect(await readSwitchMode(0)).toBe('pending');
        m.settingFind.mockResolvedValue(null);
        expect(await readSwitchMode(0)).toBe('auto');
    });
    it('valor raro en el documento no abre la puerta: solo "pending" cambia, el resto es auto del env', async () => {
        m.settingFind.mockResolvedValue({ mode: 'basura' });
        expect(await readSwitchMode(0)).toBe('auto');
    });
    it('cache de 30 s y escritura que la refresca', async () => {
        m.settingFind.mockResolvedValue({ mode: 'auto' });
        expect(await readSwitchMode(30_000, 1000)).toBe('auto');
        m.settingFind.mockResolvedValue({ mode: 'pending' });
        expect(await readSwitchMode(30_000, 2000)).toBe('auto');
        expect(await readSwitchMode(30_000, 40_000)).toBe('pending');
        await writeSwitchMode('auto');
        expect(await readSwitchMode()).toBe('auto');
        expect(m.settingUpdate).toHaveBeenCalledWith({ key: 'auto-approve' }, expect.objectContaining({ $set: expect.objectContaining({ mode: 'auto' }) }), { upsert: true });
    });
    it('writeSwitchMode propaga el fallo (el endpoint responde 503)', async () => {
        m.settingUpdate.mockRejectedValue(new Error('mongo'));
        await expect(writeSwitchMode('pending')).rejects.toThrow('mongo');
    });
});

describe('contadores y tokens (store)', () => {
    it('incrementCounter devuelve el valor ya incrementado y reintenta una carrera de upsert', async () => {
        m.counterUpdate.mockResolvedValueOnce({ n: 3 });
        expect(await incrementCounter('k', 1000)).toBe(3);
        m.counterUpdate.mockRejectedValueOnce(Object.assign(new Error('dup'), { code: 11000 })).mockResolvedValueOnce({ n: 1 });
        expect(await incrementCounter('k', 1000)).toBe(1);
        m.counterUpdate.mockRejectedValue(new Error('otro'));
        await expect(incrementCounter('k', 1000)).rejects.toThrow('otro');
    });
    it('incrementCounter usa $inc atomico con upsert (nunca $set) y filtra por clave', async () => {
        m.counterUpdate.mockResolvedValue({ n: 1 });
        await incrementCounter('ip:abc:7', 1000, 5_000);
        const [filter, update, options] = m.counterArgs.mock.calls[0];
        expect(filter).toEqual({ key: 'ip:abc:7' });
        expect(update.$inc).toEqual({ n: 1 });
        expect(update).not.toHaveProperty('$set');
        expect(update.$setOnInsert.expireAt).toEqual(new Date(6_000));
        expect(options).toEqual({ upsert: true, new: true });
    });
    it('releaseCounter resta 1 solo si n > 0 (nunca negativo) y propaga el fallo', async () => {
        await releaseCounter('approved:1');
        expect(m.counterRelease).toHaveBeenCalledWith({ key: 'approved:1', n: { $gt: 0 } }, { $inc: { n: -1 } });
        m.counterRelease.mockRejectedValueOnce(new Error('mongo'));
        await expect(releaseCounter('k')).rejects.toThrow('mongo');
    });
    it('si el contador no devuelve documento cuenta como lleno (nunca como libre)', async () => {
        m.counterUpdate.mockResolvedValue(null);
        expect(await incrementCounter('k', 1000)).toBe(Number.POSITIVE_INFINITY);
    });
    it('consumeFormToken: primera vez true, duplicado false, otro error se propaga', async () => {
        m.tokenCreate.mockResolvedValueOnce({});
        expect(await consumeFormToken('t', 1000)).toBe(true);
        m.tokenCreate.mockRejectedValueOnce(Object.assign(new Error('dup'), { code: 11000 }));
        expect(await consumeFormToken('t', 1000)).toBe(false);
        m.tokenCreate.mockRejectedValueOnce(new Error('mongo'));
        await expect(consumeFormToken('t', 1000)).rejects.toThrow('mongo');
        expect(JSON.stringify(m.tokenCreate.mock.calls)).not.toContain('"t"'); // se guarda el hash, no el token
    });
    it('mailboxAlreadyUsed solo cuenta cuentas creadas y usa la clave de buzon', async () => {
        m.attemptExists.mockResolvedValue({ _id: 1 });
        expect(await mailboxAlreadyUsed('A.na+x@gmail.com')).toBe(true);
        expect(m.attemptExists).toHaveBeenCalledWith(expect.objectContaining({ mailboxKey: 'ana@gmail.com', userId: { $ne: null } }));
        m.attemptExists.mockResolvedValue(null);
        expect(await mailboxAlreadyUsed('b@x.es')).toBe(false);
        expect(await mailboxAlreadyUsed('roto')).toBe(false);
    });
});
