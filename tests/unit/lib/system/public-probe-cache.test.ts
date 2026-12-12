// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
    cachedPublicProbe,
    resetPublicProbeCacheForTests,
    type PublicProbeResult,
} from '@/lib/system/public-probe-cache';

const OK: PublicProbeResult = { status: 200, body: { status: 'ok' } };

beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(1_000_000);
    resetPublicProbeCacheForTests();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('cachedPublicProbe', () => {
    it('coalesce concurrentes y cachea el resultado durante el TTL', async () => {
        const probe = vi.fn(async () => OK);
        const [a, b] = await Promise.all([
            cachedPublicProbe('k', probe, 5_000),
            cachedPublicProbe('k', probe, 5_000),
        ]);
        expect(a).toBe(OK);
        expect(b).toBe(OK);
        expect(probe).toHaveBeenCalledTimes(1);

        vi.setSystemTime(1_000_000 + 4_999);
        await cachedPublicProbe('k', probe, 5_000);
        expect(probe).toHaveBeenCalledTimes(1);

        vi.setSystemTime(1_000_000 + 5_001);
        await cachedPublicProbe('k', probe, 5_000);
        expect(probe).toHaveBeenCalledTimes(2);
    });

    it('una sonda mas lenta que el TTL no se duplica en vuelo (A15)', async () => {
        let release!: (value: PublicProbeResult) => void;
        const probe = vi.fn(
            () => new Promise<PublicProbeResult>((resolve) => { release = resolve; }),
        );
        const first = cachedPublicProbe('k', probe, 5_000);
        // El backend tarda mas que el TTL (readiness: timeout de sonda = TTL).
        vi.setSystemTime(1_000_000 + 6_000);
        const second = cachedPublicProbe('k', probe, 5_000);
        expect(probe).toHaveBeenCalledTimes(1);

        release(OK);
        await expect(first).resolves.toBe(OK);
        await expect(second).resolves.toBe(OK);

        // Y el TTL corre desde el fin: 4,999 s despues sigue cacheado.
        vi.setSystemTime(1_000_000 + 6_000 + 4_999);
        await cachedPublicProbe('k', probe, 5_000);
        expect(probe).toHaveBeenCalledTimes(1);
    });

    it('un rechazo no se cachea: la siguiente peticion vuelve a sondear', async () => {
        const probe = vi.fn()
            .mockRejectedValueOnce(new Error('boom'))
            .mockResolvedValue(OK);
        await expect(cachedPublicProbe('k', probe, 5_000)).rejects.toThrow('boom');
        await expect(cachedPublicProbe('k', probe, 5_000)).resolves.toBe(OK);
        expect(probe).toHaveBeenCalledTimes(2);
    });
});
