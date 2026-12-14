import { describe, expect, it, vi } from 'vitest';
import { retryOnceOnUnavailable } from '@/lib/research/dashboard-retry';

describe('retryOnceOnUnavailable: motor al entrar', () => {
    it('un fallo transitorio se recupera sin declarar desconectado', async () => {
        const load = vi.fn()
            .mockRejectedValueOnce(new Error('502'))
            .mockResolvedValueOnce('ok');
        await expect(retryOnceOnUnavailable(load, () => true, 0, async () => undefined)).resolves.toBe('ok');
        expect(load).toHaveBeenCalledTimes(2);
    });
    it('un error que no es de motor no se reintenta', async () => {
        const load = vi.fn().mockRejectedValue(new Error('404'));
        await expect(retryOnceOnUnavailable(load, () => false, 0, async () => undefined)).rejects.toThrow('404');
        expect(load).toHaveBeenCalledTimes(1);
    });
    it('si el reintento también cae, el error se propaga', async () => {
        const load = vi.fn().mockRejectedValue(new Error('502'));
        await expect(retryOnceOnUnavailable(load, () => true, 0, async () => undefined)).rejects.toThrow('502');
        expect(load).toHaveBeenCalledTimes(2);
    });
});
