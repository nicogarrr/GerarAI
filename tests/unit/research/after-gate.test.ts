import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { afterGate } from '@/lib/research/after-gate';

describe('afterGate', () => {
    it('no arranca hasta que se abre la puerta', async () => {
        const run = vi.fn(async () => 7);
        const gate = afterGate(run);
        await Promise.resolve();
        await Promise.resolve();
        expect(run).not.toHaveBeenCalled();
        gate.open();
        await expect(gate.promise).resolves.toBe(7);
        expect(run).toHaveBeenCalledTimes(1);
    });
    it('abrir varias veces arranca una sola vez', async () => {
        const run = vi.fn(async () => 1);
        const gate = afterGate(run);
        gate.open();
        gate.open();
        await gate.promise;
        expect(run).toHaveBeenCalledTimes(1);
    });
    it('propaga el rechazo de run por la promesa', async () => {
        const gate = afterGate(async () => {
            throw new Error('boom');
        });
        gate.open();
        await expect(gate.promise).rejects.toThrow('boom');
    });
});

describe('cableado en /research', () => {
    const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
    it('la clasificacion diferida espera a los snapshots visibles y la puerta se abre siempre', () => {
        expect(page).toMatch(/const classifyGate = blocking \? null : afterGate\(runClassification\);/);
        expect(page).toMatch(/classifyGate \? classifyGate\.promise : runClassification\(\)/);
        expect(page).toMatch(/try \{\s*visible = classification\.pressure[\s\S]*?snapshotsToRead\.length[\s\S]*?\} finally \{[\s\S]*?classifyGate\?\.open\(\);\s*\}/);
    });
});
