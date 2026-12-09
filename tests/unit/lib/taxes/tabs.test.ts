import { describe, expect, it } from 'vitest';
import { asTaxTab } from '@/lib/taxes/tabs';

describe('asTaxTab', () => {
    it('acepta las cuatro pestañas', () => {
        expect(asTaxTab('resumen')).toBe('resumen');
        expect(asTaxTab('irpf')).toBe('irpf');
        expect(asTaxTab('modelo720')).toBe('modelo720');
        expect(asTaxTab('cosecha')).toBe('cosecha');
    });

    it('un valor ausente o desconocido cae en resumen', () => {
        expect(asTaxTab(undefined)).toBe('resumen');
        expect(asTaxTab(null)).toBe('resumen');
        expect(asTaxTab('')).toBe('resumen');
        expect(asTaxTab('otra')).toBe('resumen');
    });
});
