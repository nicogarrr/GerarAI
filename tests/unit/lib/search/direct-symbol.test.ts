// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { directSymbolFor } from '@/lib/search/direct-symbol';

const msft = [{ symbol: 'MSFT', name: 'Microsoft Corp' }];

describe('directSymbolFor (auditoría 0d1ed8cf)', () => {
    it('«Microsoft» no es un pseudo-símbolo: ni directo ni segunda empresa', () => {
        expect(directSymbolFor('Microsoft', msft, false)).toBeNull();
        expect(directSymbolFor('microsoft', [], false)).toBeNull();
    });
    it('un nombre corto que casa con la empresa devuelta tampoco («apple»)', () => {
        expect(directSymbolFor('apple', [{ symbol: 'AAPL', name: 'Apple Inc' }], false)).toBeNull();
    });
    it('una sección exacta («tesis») suprime el directo', () => {
        expect(directSymbolFor('tesis', [{ symbol: 'TESIS.IS', name: 'Tesis Tekstil' }], true)).toBeNull();
    });
    it('con forma de ticker y sin resultados sigue ofreciendo la ficha', () => {
        expect(directSymbolFor('ko', [], false)).toBe('KO');
        expect(directSymbolFor('sap.de', [], false)).toBe('SAP.DE');
        expect(directSymbolFor('brk.b', [], false)).toBe('BRK.B');
        expect(directSymbolFor('itx.mc', [{ symbol: 'ITX', name: 'Itex Corp' }], false)).toBe('ITX.MC');
    });
    it('si el símbolo exacto ya está en resultados, no se duplica', () => {
        expect(directSymbolFor('ko', [{ symbol: 'KO', name: 'Coca-Cola Co' }], false)).toBeNull();
    });
});
