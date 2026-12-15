import { beforeEach, describe, expect, it, vi } from 'vitest';

// thesis-share.actions (#6282): crear/revocar enlaces públicos exige sesión,
// el ticker viaja en mayúsculas, el fallo del backend es mensaje genérico
// (nunca detalles internos), y el estado desconocido es null, no una tesis rota.
const mocks = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    revalidatePath: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('next/cache', () => ({ revalidatePath: mocks.revalidatePath }));

import { AppError } from '@/lib/types/errors';
import {
    createThesisShareLink,
    getThesisShareState,
    revokeThesisShareLinks,
} from '@/lib/actions/thesis-share.actions';

beforeEach(() => {
    mocks.researchRequest.mockReset();
    mocks.requireAuthenticatedUser.mockReset().mockResolvedValue({ id: 'u1' });
    mocks.revalidatePath.mockReset();
});

describe('getThesisShareState', () => {
    it('devuelve el estado cuando el backend responde', async () => {
        const state = { active: true, created_at: '2026-11-01', last_used_at: null };
        mocks.researchRequest.mockResolvedValue(state);
        await expect(getThesisShareState('asts')).resolves.toEqual(state);
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/thesis/ASTS/share', { timeoutMs: 8_000 });
    });

    it.each([{}, { active: 'false' }, { active: null }, null])('respuesta no verificable (%j): estado desconocido', async (payload) => {
        mocks.researchRequest.mockResolvedValue(payload);
        await expect(getThesisShareState('TEST')).resolves.toBeNull();
    });

    it('fallo del backend: null, el estado queda desconocido', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('backend caído'));
        await expect(getThesisShareState('ASTS')).resolves.toBeNull();
    });
});

describe('createThesisShareLink', () => {
    it('crea el enlace: exige sesión, normaliza el ticker y revalida la tesis', async () => {
        mocks.researchRequest.mockResolvedValue({ path: '/t/gts_nuevo' });
        await expect(createThesisShareLink('asts')).resolves.toEqual({ ok: true, path: '/t/gts_nuevo' });
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/thesis/ASTS/share', { method: 'POST' });
        expect(mocks.revalidatePath).toHaveBeenCalledWith('/research/ASTS/tesis');
    });

    it('error 4xx de negocio: llega su mensaje; error interno: mensaje genérico', async () => {
        mocks.researchRequest.mockRejectedValueOnce(new AppError('La tesis no está publicada', 'NOT_PUBLISHED', 409));
        const business = await createThesisShareLink('ASTS');
        expect(business).toEqual({ ok: false, message: 'La tesis no está publicada' });

        mocks.researchRequest.mockRejectedValueOnce(new AppError('detalle interno del proveedor', 'EXTERNAL_API_ERROR', 400));
        const external = await createThesisShareLink('ASTS');
        expect(external).toEqual({ ok: false, message: 'No se pudo completar la operación. Inténtalo de nuevo.', uncertain: true });
        expect(external.ok === false && external.message).not.toContain('detalle interno');

        mocks.researchRequest.mockRejectedValueOnce(new AppError('boom', 'INTERNAL', 500));
        const internal = await createThesisShareLink('ASTS');
        expect(internal).toEqual({ ok: false, message: 'No se pudo completar la operación. Inténtalo de nuevo.', uncertain: true });
        expect(internal.ok === false && internal.message).not.toContain('boom');

        mocks.researchRequest.mockRejectedValueOnce(new Error('red'));
        const generic = await createThesisShareLink('ASTS');
        expect(generic).toEqual({ ok: false, message: 'No se pudo completar la operación. Inténtalo de nuevo.', uncertain: true });
    });
});

describe('revokeThesisShareLinks', () => {
    it('revoca: exige sesión, DELETE y revalida la tesis', async () => {
        mocks.researchRequest.mockResolvedValue({ revoked: 2 });
        await expect(revokeThesisShareLinks('asts')).resolves.toEqual({ ok: true, path: '' });
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/thesis/ASTS/share', { method: 'DELETE' });
        expect(mocks.revalidatePath).toHaveBeenCalledWith('/research/ASTS/tesis');
    });

    it('fallo del backend: mensaje genérico, sin estado inventado', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('backend caído'));
        const result = await revokeThesisShareLinks('ASTS');
        expect(result).toEqual({ ok: false, message: 'No se pudo completar la operación. Inténtalo de nuevo.', uncertain: true });
    });
});

describe('createThesisShareLink: el detalle en inglés del motor sale en español', () => {
    const GENERIC = 'No se pudo completar la operación. Inténtalo de nuevo.';

    it.each([
        [404, 'No published thesis for ticker'],
        [409, 'Thesis is not publishable'],
        [404, 'Company not found'],
    ])('POST /share %i «%s»: mensaje en español, sin el texto original', async (status, detail) => {
        mocks.researchRequest.mockRejectedValueOnce(new AppError(detail, 'RESEARCH_API_ERROR', status));
        const result = await createThesisShareLink('ASTS');
        expect(result.ok).toBe(false);
        const message = result.ok === false ? result.message : '';
        expect(message).not.toBe(detail);
        expect(message).not.toMatch(/\b(not|published|publishable|thesis|ticker|company|found)\b/i);
        expect(message.length).toBeGreaterThan(10);
    });

    it('revocar: 404 en inglés también sale en español', async () => {
        mocks.researchRequest.mockRejectedValueOnce(new AppError('Company not found', 'RESEARCH_API_ERROR', 404));
        const result = await revokeThesisShareLinks('ASTS');
        expect(result.ok === false && result.message).not.toMatch(/not found/i);
    });

    it('el español del motor pasa intacto y 5xx sigue siendo genérico', async () => {
        mocks.researchRequest.mockRejectedValueOnce(new AppError('La tesis no está publicada', 'RESEARCH_API_ERROR', 409));
        expect(await createThesisShareLink('ASTS')).toEqual({ ok: false, message: 'La tesis no está publicada' });
        mocks.researchRequest.mockRejectedValueOnce(new AppError('Internal Server Error', 'RESEARCH_API_ERROR', 500));
        expect(await createThesisShareLink('ASTS')).toEqual({ ok: false, message: GENERIC, uncertain: true });
    });
});

describe('respuesta de escritura sin confirmación', () => {
    it.each([{}, { path: '' }, { path: '/inicio' }, { path: '/t/gts_falso?extra=1' }])(
        'no presenta como enlace un resultado no verificable %j', async (payload) => {
            mocks.researchRequest.mockResolvedValueOnce(payload);
            await expect(createThesisShareLink('ASTS')).resolves.toMatchObject({ ok: false, uncertain: true });
        },
    );

    it('solo confirma la revocación con un recuento válido, incluido cero', async () => {
        mocks.researchRequest.mockResolvedValueOnce({}).mockResolvedValueOnce({ revoked: 0 });
        await expect(revokeThesisShareLinks('ASTS')).resolves.toMatchObject({ ok: false, uncertain: true });
        await expect(revokeThesisShareLinks('ASTS')).resolves.toEqual({ ok: true, path: '' });
    });
});
