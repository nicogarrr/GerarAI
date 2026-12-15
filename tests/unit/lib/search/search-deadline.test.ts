import { describe, expect, it } from 'vitest';

import { SEARCH_DEADLINE_MS, withSearchDeadline } from '@/lib/search/search-deadline';

describe('withSearchDeadline: la paleta no cuelga con el motor degradado', () => {
    it('resuelve lo que llega a tiempo', async () => {
        await expect(withSearchDeadline(async () => 'ok', 1000)).resolves.toBe('ok');
    });

    it('vence con TimeoutError si la búsqueda no responde', async () => {
        const never = () => new Promise<string>(() => undefined);
        await expect(withSearchDeadline(never, 10)).rejects.toMatchObject({ name: 'TimeoutError' });
    });

    it('abortar la consulta rechaza al momento, sin esperar al tope', async () => {
        const controller = new AbortController();
        const never = () => new Promise<string>(() => undefined);
        const pending = withSearchDeadline(never, 60_000, controller.signal);
        controller.abort();
        await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    });

    it('el tope por defecto acota la espera a segundos, no a infinito', () => {
        expect(SEARCH_DEADLINE_MS).toBeGreaterThan(0);
        expect(SEARCH_DEADLINE_MS).toBeLessThanOrEqual(10_000);
    });
});
