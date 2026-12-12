import { describe, expect, it, vi } from 'vitest';

import { runBulk } from '@/lib/alerts/bulk-run';

describe('runBulk (A15 flujos F-7)', () => {
    it('un fallo a mitad no aborta el resto y separa hechas de fallidas', async () => {
        const action = vi.fn(async (id: string) => {
            if (id === 'b') throw new Error('motor caído');
        });
        const progress: Array<[number, number]> = [];
        const result = await runBulk(['a', 'b', 'c'], action, {
            onProgress: (done, total) => progress.push([done, total]),
        });
        expect(action).toHaveBeenCalledTimes(3);
        expect(result.done).toEqual(['a', 'c']);
        expect(result.failed).toEqual(['b']);
        expect(result.firstError).toBeInstanceOf(Error);
        expect(progress).toEqual([[1, 3], [2, 3], [3, 3]]);
    });

    it('sin fallos: todo hecho y firstError nulo', async () => {
        const result = await runBulk(['a', 'b'], async () => undefined);
        expect(result).toEqual({ done: ['a', 'b'], failed: [], firstError: null });
    });

    it('los errores de redirect se relanzan, no cuentan como fallo del elemento', async () => {
        const redirect = new Error('NEXT_REDIRECT');
        await expect(runBulk(['a', 'b'], async () => { throw redirect; }, {
            shouldRethrow: (error) => error === redirect,
        })).rejects.toBe(redirect);
    });
});
