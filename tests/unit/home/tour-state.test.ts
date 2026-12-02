import { describe, expect, it } from 'vitest';

import { isTourDone, markTourDone, tourDoneKey } from '@/lib/home/tour-state';

function memoryStorage(initial: Record<string, string> = {}) {
    const data = new Map(Object.entries(initial));
    return {
        getItem: (k: string) => (data.has(k) ? data.get(k)! : null),
        setItem: (k: string, v: string) => void data.set(k, v),
        data,
    };
}

describe('tour-state', () => {
    it('la clave es por usuario, no global del navegador', () => {
        expect(tourDoneKey('u1')).toBe('cavaai:tour-done:u1');
        expect(tourDoneKey('u2')).not.toBe(tourDoneKey('u1'));
    });

    it('sin marca el tour no está hecho; al marcarlo queda hecho', () => {
        const storage = memoryStorage();
        expect(isTourDone(storage, 'u1')).toBe(false);
        markTourDone(storage, 'u1');
        expect(isTourDone(storage, 'u1')).toBe(true);
    });

    it('la marca de un usuario no oculta el tour de otro en el mismo navegador', () => {
        const storage = memoryStorage();
        markTourDone(storage, 'u1');
        expect(isTourDone(storage, 'u1')).toBe(true);
        expect(isTourDone(storage, 'u2')).toBe(false);
    });

    it('un valor distinto de «1» no cuenta como hecho', () => {
        const storage = memoryStorage({ 'cavaai:tour-done:u1': '0' });
        expect(isTourDone(storage, 'u1')).toBe(false);
    });
});
