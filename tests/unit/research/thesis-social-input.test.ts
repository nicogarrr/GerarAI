import { describe, expect, it } from 'vitest';

import { checkedText } from '@/lib/research/thesis-social-input';

describe('thesis-social-input checkedText', () => {
    it('el límite se pinta sin separador de miles: el mensaje es byte a byte el de siempre', () => {
        expect(() => checkedText('  ' + 'a'.repeat(2001), 2000)).toThrow('Máximo 2000 caracteres.');
    });
    it('recorta espacios y acepta texto opcional vacío', () => {
        expect(checkedText('  hola   mundo ', 2000)).toBe('hola mundo');
        expect(checkedText('', 280, true)).toBe('');
    });
});
