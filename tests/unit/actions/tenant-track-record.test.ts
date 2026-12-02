import { beforeEach, describe, expect, it, vi } from 'vitest';

// getTenantTrackRecord (#6234): el fallo del backend es null, nunca una
// excepción que tumbe /track-record; la página pinta el aviso role=alert.
const mocks = vi.hoisted(() => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));

import { getTenantTrackRecord, getThesisTrackRecord } from '@/lib/actions/thesis-track-record.actions';

const payload = {
    status: 'ready',
    best_horizon_reason: 'insufficient_samples',
    calibration: {},
    horizons: {},
    min_samples_best_horizon: 3,
    tickers: [],
    versions_tracked: 0,
};

beforeEach(() => {
    mocks.researchRequest.mockReset();
});

describe('getTenantTrackRecord', () => {
    it('devuelve el agregado del tenant cuando el backend responde', async () => {
        mocks.researchRequest.mockResolvedValue(payload);
        await expect(getTenantTrackRecord()).resolves.toEqual(payload);
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/thesis-track-record', { timeoutMs: 8_000 });
    });

    it('fallo del backend: null, no una excepción', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('backend caído'));
        await expect(getTenantTrackRecord()).resolves.toBeNull();
    });
});

describe('getThesisTrackRecord', () => {
    it('devuelve el track record de la empresa cuando el backend responde', async () => {
        mocks.researchRequest.mockResolvedValue(payload);
        await expect(getThesisTrackRecord('ASTS')).resolves.toEqual(payload);
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/companies/ASTS/track-record', { timeoutMs: 8_000 });
    });

    it('fallo del backend: null, la tesis no cae por ello', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('backend caído'));
        await expect(getThesisTrackRecord('ASTS')).resolves.toBeNull();
    });
});
