import { describe, expect, it, vi } from 'vitest';
import { runStrategyAudit } from '@/lib/actions/strategy-lab.actions';

const request = vi.hoisted(() => vi.fn());
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));

describe('strategy audit results', () => {
    it('distinguishes a short historical sample from an error or completed audit', async () => {
        request.mockResolvedValueOnce({ estado: 'historia_insuficiente', n_sesiones: 504, holdout_sesiones: 504, veredictos: [] });
        await expect(runStrategyAudit()).resolves.toEqual({ estado: 'historia_insuficiente' });
        expect(request).toHaveBeenCalledWith('/api/strategy-lab/runs', expect.objectContaining({ method: 'POST', retryOnTimeout: false }));
    });
});
