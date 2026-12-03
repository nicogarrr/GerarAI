import { describe, expect, it } from 'vitest';

import { thesisCatalystLabel } from '@/lib/research/catalyst-label';
import { splitNarrativeLinks } from '@/lib/research/narrative-links';
import { cleanThesisText, repairMojibake } from '@/lib/research/thesis-text';

const t = ((key: string) => key) as never;
const BROKEN = 'PrÃ³ximos resultados';

describe('repairMojibake', () => {
    it('deshace UTF-8 leído como Latin-1', () => {
        expect(repairMojibake(BROKEN)).toBe('Próximos resultados');
        expect(repairMojibake('AtenciÃ³n: reuniÃ³n')).toBe('Atención: reunión');
    });
    it('mojibake mezclado con un carácter fuera de Latin-1 devuelve el texto idéntico', () => {
        expect(repairMojibake('PrÃ³ximos Ł')).toBe('PrÃ³ximos Ł');
        expect(repairMojibake('Ã³Ł')).toBe('Ã³Ł');
    });
    it('texto correcto o con caracteres fuera de Latin-1 queda igual', () => {
        expect(repairMojibake('Próximos resultados')).toBe('Próximos resultados');
        expect(repairMojibake('Ã© € Ã³')).toBe('Ã© € Ã³');
        expect(repairMojibake('')).toBe('');
    });
    it('secuencia inválida como UTF-8 no se toca', () => {
        expect(repairMojibake('Ã(')).toBe('Ã(');
        expect(repairMojibake('x\u0080Ã\u0080')).toBe('x\u0080Ã\u0080');
    });
});

describe('catalizadores con mojibake guardado', () => {
    it('la etiqueta rota se pinta bien y en inglés se traduce', () => {
        expect(thesisCatalystLabel(BROKEN, 'es', t)).toBe('Próximos resultados');
        expect(thesisCatalystLabel(BROKEN, 'en', t)).toBe('research.memo.catalystNextEarnings');
    });
    it('cleanThesisText también repara el texto, no las URLs', () => {
        expect(cleanThesisText(`${BROKEN} https://x.com/a`)).toBe('Próximos resultados https://x.com/a');
    });
});

describe('splitNarrativeLinks', () => {
    it('«Fuente: <url>.» rotula el enlace con el dominio, no con «Fuente»', () => {
        const out = splitNarrativeLinks('Medio: Yahoo. Fuente: https://www.finance.yahoo.com/news/a-1.html.', 'Fuente');
        const link = out.find((s) => s.kind === 'link');
        expect(link).toEqual({ kind: 'link', href: 'https://www.finance.yahoo.com/news/a-1.html', label: 'finance.yahoo.com' });
        expect(out.at(-1)).toEqual({ kind: 'text', value: '.' });
        expect(out.some((s) => s.kind === 'text' && s.value === 'Fuente')).toBe(false);
    });
    it('«Source:» en inglés también rotula con el dominio', () => {
        const link = splitNarrativeLinks('Source: https://a.com/x.', 'Source').find((s) => s.kind === 'link');
        expect(link).toEqual({ kind: 'link', href: 'https://a.com/x', label: 'a.com' });
    });
    it('el «)» legítimo de la URL se conserva; el desbalanceado se recorta', () => {
        const a = splitNarrativeLinks('Fuente: https://x.com/Foo_(bar).', 'Fuente');
        expect(a[1]).toEqual({ kind: 'link', href: 'https://x.com/Foo_(bar)', label: 'x.com' });
        const b = splitNarrativeLinks('(ver https://x.com/a).', 'Fuente');
        expect(b.find((s) => s.kind === 'link')).toMatchObject({ href: 'https://x.com/a' });
        const c = splitNarrativeLinks('Fuente: https://x.com/Foo_(bar)).', 'Fuente');
        expect(c[1]).toMatchObject({ href: 'https://x.com/Foo_(bar)' });
    });
    it('un enlace suelto conserva la etiqueta genérica', () => {
        expect(splitNarrativeLinks('Ver https://a.com/x ahora', 'Fuente')).toEqual([
            { kind: 'text', value: 'Ver ' },
            { kind: 'link', href: 'https://a.com/x', label: 'Fuente' },
            { kind: 'text', value: ' ahora' },
        ]);
    });
    it('sin enlace («N/D») no inventa ninguno', () => {
        expect(splitNarrativeLinks('Fuente: N/D (enlace original no disponible).', 'Fuente')).toEqual([
            { kind: 'text', value: 'Fuente: N/D (enlace original no disponible).' },
        ]);
    });
});

describe('ThesisMemo usa los helpers', () => {
    it('NarrativeText parte el párrafo con splitNarrativeLinks', async () => {
        const { readFileSync } = await import('node:fs');
        const src = readFileSync('components/research/ThesisMemo.tsx', 'utf8');
        expect(src).toMatch(/splitNarrativeLinks\(text, sourceLabel\)/);
    });
});
