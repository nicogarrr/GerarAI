import { describe, expect, it } from 'vitest';

import {
    mergeViewPrefs,
    parseViewPrefsSpec,
    serializeViewPrefsSpec,
} from '@/lib/ui/view-prefs-spec';

describe('view-prefs-spec (columnas/filtros sincronizados, P2.6)', () => {
    it('serializa y parsea la spec canónica', () => {
        const prefs = { 'cols-screener': 'name,mktcap', 'view-screener': 'sector=Energy&orden=cap' };
        const spec = serializeViewPrefsSpec(prefs);
        expect(spec).toBe('v1|cols-screener=name%2Cmktcap;view-screener=sector%3DEnergy%26orden%3Dcap');
        expect(parseViewPrefsSpec(spec)).toEqual(prefs);
        expect(parseViewPrefsSpec('v1|')).toEqual({});
    });

    it('rechaza specs ilegibles o no canónicas', () => {
        expect(parseViewPrefsSpec(null)).toBeNull();
        expect(parseViewPrefsSpec('cols-screener=name')).toBeNull();
        // Claves desordenadas: no canónica.
        expect(parseViewPrefsSpec('v1|view-screener=x;cols-screener=y')).toBeNull();
        // Clave duplicada.
        expect(parseViewPrefsSpec('v1|cols-a=x;cols-a=y')).toBeNull();
        // Clave con forma inválida y valor con separador colado.
        expect(parseViewPrefsSpec('v1|Cols_A=x')).toBeNull();
        expect(parseViewPrefsSpec('v1|cols-a=x%7Cy')).toBeNull();
        expect(parseViewPrefsSpec(`v1|cols-a=${'x'.repeat(1100)}`)).toBeNull();
    });

    it('acota entradas y valores al serializar', () => {
        const many: Record<string, string> = {};
        for (let i = 0; i < 30; i += 1) many[`cols-t${i}`] = 'name';
        many['view-larga'] = 'x'.repeat(500);
        const parsed = parseViewPrefsSpec(serializeViewPrefsSpec(many));
        expect(Object.keys(parsed ?? {})).toHaveLength(16);
        expect(parsed?.['view-larga']).toBeUndefined();
    });

    it('fusiona lo local mandando por clave y la cuenta completando', () => {
        const merged = mergeViewPrefs(
            { 'cols-screener': 'name' },
            { 'cols-screener': 'mktcap', 'view-screener': 'sector=Energy' },
        );
        expect(merged).toEqual({ 'cols-screener': 'name', 'view-screener': 'sector=Energy' });
    });
});
