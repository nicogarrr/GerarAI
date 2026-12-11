/**
 * Lote 29 de cobertura frontend: actions/sotp (guardado/borrado del desglose
 * por partes y trabajos del valorador de expertos). Baseline medido: 0/35 en
 * main (las suites de componentes mockean estas acciones).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    researchRequest: vi.fn(async (): Promise<{ job: { id: number; status: string } | null }> => ({ job: null })),
    revalidatePath: vi.fn(),
    sotpModelFromForm: vi.fn(),
    getT: vi.fn(async () => (key: string) => `trad:${key}`),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));
vi.mock('next/cache', () => ({ revalidatePath: mocks.revalidatePath }));
vi.mock('@/lib/research/sotp', () => ({ sotpModelFromForm: mocks.sotpModelFromForm }));
vi.mock('@/lib/i18n/server', () => ({ getT: mocks.getT }));

import {
    deleteSotpResult, getLatestSotpAgentsJob, saveSotpResult, startSotpAgentsJob,
} from '@/lib/actions/sotp.actions';
import { AppError } from '@/lib/types/errors';

const COUNTS = { parts: 2, dilution: 1, scenarios: 1 };

beforeEach(() => {
    vi.clearAllMocks();
    mocks.researchRequest.mockResolvedValue({ job: null });
});

describe('saveSotpResult: validacion primero, el historico nunca se ensucia con un modelo invalido', () => {
    it('modelo invalido -> { ok:false, cause:validation } SIN llamar al backend', async () => {
        mocks.sotpModelFromForm.mockReturnValue({ ok: false, message: 'faltan partes' });
        const out = await saveSotpResult('san', COUNTS, new FormData());
        expect(out).toEqual({ ok: false, cause: 'validation', message: 'faltan partes' });
        expect(mocks.researchRequest).not.toHaveBeenCalled();
        expect(mocks.revalidatePath).not.toHaveBeenCalled();
    });
    it('modelo valido -> PUT del modelo y refresco de la ficha', async () => {
        // El parser recibe un getter de FormData y el traductor: se ejercitan.
        mocks.sotpModelFromForm.mockImplementation(
            (get: (k: string) => string, _c: unknown, tr: (k: string, v?: Record<string, string | number>) => string) => {
                expect(get('part_0_name')).toBe('Banca');
                expect(get('ausente')).toBe('');
                expect(tr('errors.x', { n: 1 })).toBe('trad:errors.x');
                return { ok: true, model: { parts: [] } };
            });
        const fd = new FormData();
        fd.set('part_0_name', 'Banca');
        const out = await saveSotpResult('san', COUNTS, fd);
        expect(out).toEqual({ ok: true });
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/valuation/SAN/sotp', { method: 'PUT', body: JSON.stringify({ parts: [] }) });
        expect(mocks.revalidatePath).toHaveBeenCalledWith('/research/SAN');
        // El ticker viaja en mayusculas aunque llegue en minusculas.
    });
    it('422 del backend -> validation con su mensaje; otro error se propaga; redirect de Next se propaga', async () => {
        mocks.sotpModelFromForm.mockReturnValue({ ok: true, model: {} });
        mocks.researchRequest.mockRejectedValueOnce(new AppError('duplicado', 'VALIDATION', 422));
        expect(await saveSotpResult('SAN', COUNTS, new FormData()))
            .toEqual({ ok: false, cause: 'validation', message: 'duplicado' });
        mocks.researchRequest.mockRejectedValueOnce(new AppError('caido', 'UPSTREAM', 500));
        await expect(saveSotpResult('SAN', COUNTS, new FormData())).rejects.toThrow('caido');
        const redirect = Object.assign(new Error('NEXT_REDIRECT'), { digest: 'NEXT_REDIRECT;/x' });
        mocks.researchRequest.mockRejectedValueOnce(redirect);
        await expect(saveSotpResult('SAN', COUNTS, new FormData())).rejects.toBe(redirect);
    });
});

describe('deleteSotpResult / trabajos del valorador de expertos', () => {
    it('borrado: DELETE y refresco', async () => {
        expect(await deleteSotpResult('itx.mc')).toEqual({ ok: true });
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/valuation/ITX.MC/sotp', { method: 'DELETE' });
        expect(mocks.revalidatePath).toHaveBeenCalledWith('/research/ITX.MC');
    });
    it('startSotpAgentsJob: sesion, ticker saneado, POST a generate', async () => {
        mocks.researchRequest.mockResolvedValueOnce({ job: { id: 7, status: 'queued' } });
        expect(await startSotpAgentsJob('san.mc')).toEqual({ id: 7, status: 'queued' });
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/valuation/SAN.MC/sotp/generate', { method: 'POST' });
    });
    it('ticker invalido -> «Ticker no válido» sin tocar red', async () => {
        await expect(startSotpAgentsJob('SAN;DROP')).rejects.toThrow('Ticker no válido');
        await expect(startSotpAgentsJob('X'.repeat(21))).rejects.toThrow('Ticker no válido');
        await expect(getLatestSotpAgentsJob('  ')).rejects.toThrow('Ticker no válido');
        expect(mocks.researchRequest).not.toHaveBeenCalled();
    });
    it('getLatestSotpAgentsJob: solo refresca la ficha cuando el trabajo termino bien', async () => {
        mocks.researchRequest.mockResolvedValueOnce({ job: { id: 1, status: 'succeeded' } });
        await getLatestSotpAgentsJob('SAN');
        expect(mocks.revalidatePath).toHaveBeenCalledWith('/research/SAN');
        mocks.revalidatePath.mockClear();
        mocks.researchRequest.mockResolvedValueOnce({ job: { id: 2, status: 'running' } });
        expect(await getLatestSotpAgentsJob('SAN')).toEqual({ id: 2, status: 'running' });
        expect(mocks.revalidatePath).not.toHaveBeenCalled();
        mocks.researchRequest.mockResolvedValueOnce({ job: null });
        expect(await getLatestSotpAgentsJob('SAN')).toBeNull();
        expect(mocks.revalidatePath).not.toHaveBeenCalled();
    });
});
