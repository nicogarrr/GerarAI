import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');

describe('watchlist 52 semanas usa la unidad del precio', () => {
    it('fila, aviso y orden pasan por rangeInPriceUnit antes de rangeDistances', () => {
        expect(page.match(/rangeInPriceUnit\(/g)?.length).toBe(3);
        expect(page).not.toMatch(/rangeDistances\([^)]*monitor\??\.low_52w/);
    });
    it('las etiquetas del rango usan los extremos convertidos y la divisa de la fila', () => {
        expect(page).toMatch(/rangePart\(t\('watchlist\.page\.range52wMax'\), range\.high,/);
        expect(page).toMatch(/rangePart\(t\('watchlist\.page\.range52wMin'\), range\.low,/);
        expect(page).toMatch(/const monitorCurrency = monitored\.currency;/);
    });
});
