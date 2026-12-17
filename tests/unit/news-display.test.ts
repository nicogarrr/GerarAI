import { describe, expect, it } from 'vitest';

import {
    dedupeArticles,
    dedupeNewsEvents,
    dedupeRepeatedHeadline,
    excludeShownGuideNews,
    newsDedupeKeys,
    newsDisplayTitle,
    orderedDedupedNewsEvents,
    sortNewsChronological,
    stripLeadingTicker,
    stripSourceSuffix,
    untokenizeHeadline,
} from '@/lib/news-display';

// Reglas de pintado de titulares de lib/news-display.ts: nunca se recorta el
// verbatim de la fuente; solo se quita lo que la propia app añadió (prefijo de
// ticker F175, sufijo de fuente) o lo que ya se pinta en otro campo.

describe('newsDisplayTitle', () => {
    it('quita el prefijo de ticker solo en titulares generados (headlineFromSource === false)', () => {
        expect(newsDisplayTitle('AAPL 8-K presentado ante la SEC', 'AAPL', false)).toBe(
            '8-K presentado ante la SEC',
        );
    });

    it('respeta un titular real de la fuente aunque empiece por el ticker', () => {
        expect(newsDisplayTitle('AAPL sube un 3% tras resultados', 'AAPL', true)).toBe(
            'AAPL sube un 3% tras resultados',
        );
    });

    it('con el original persistido pinta el verbatim y no repite el ticker', () => {
        expect(
            newsDisplayTitle(
                'ASTS AST SpaceMobile announces quarterly results',
                'ASTS',
                true,
                'AST SpaceMobile announces quarterly results',
            ),
        ).toBe('AST SpaceMobile announces quarterly results');
    });

    it('no pinta el original si el título guardado no es «TICKER » + original', () => {
        expect(
            newsDisplayTitle('ASTS cae con fuerza', 'ASTS', true, 'AST SpaceMobile announces results'),
        ).toBe('ASTS cae con fuerza');
    });

    it('sin ticker o sin flag no recorta nada', () => {
        expect(newsDisplayTitle('AAPL 8-K presentado', null, false)).toBe('AAPL 8-K presentado');
        expect(newsDisplayTitle('AAPL 8-K presentado', 'AAPL', undefined)).toBe('AAPL 8-K presentado');
    });

    it('compone con untokenize y dedupe: titular GDELT tokenizado y repetido', () => {
        expect(
            newsDisplayTitle(
                'AST SpaceMobile , Inc . ( ASTS ) AST SpaceMobile , Inc . ( ASTS )',
                'ASTS',
                false,
            ),
        ).toBe('AST SpaceMobile, Inc. (ASTS)');
    });
});

describe('untokenizeHeadline', () => {
    it('recoloca la puntuación separada por espacios (GDELT)', () => {
        expect(untokenizeHeadline('AST SpaceMobile , Inc . ( ASTS )')).toBe('AST SpaceMobile, Inc. (ASTS)');
    });

    it('colapsa dobles espacios y no toca texto ya limpio', () => {
        expect(untokenizeHeadline('Titular  con   espacios')).toBe('Titular con espacios');
        expect(untokenizeHeadline('Apple, Inc. (AAPL)')).toBe('Apple, Inc. (AAPL)');
    });
});

describe('stripSourceSuffix', () => {
    it('quita el sufijo « - Fuente» cuando coincide con la fuente pintada aparte', () => {
        expect(stripSourceSuffix('Las ventas caen - Reuters', 'Reuters')).toBe('Las ventas caen');
        expect(stripSourceSuffix('Las ventas caen - Reuters.', 'Reuters')).toBe('Las ventas caen');
    });

    it('no toca el titular si el sufijo es de otra fuente o no hay fuente', () => {
        expect(stripSourceSuffix('Las ventas caen - Bloomberg', 'Reuters')).toBe('Las ventas caen - Bloomberg');
        expect(stripSourceSuffix('Las ventas caen - Reuters', null)).toBe('Las ventas caen - Reuters');
    });
});

describe('stripLeadingTicker', () => {
    it('quita el ticker pegado con separador o paréntesis', () => {
        expect(stripLeadingTicker('ASTS: cae un 5%', 'ASTS')).toBe('cae un 5%');
        expect(stripLeadingTicker('ASTS - cae un 5%', 'ASTS')).toBe('cae un 5%');
        expect(stripLeadingTicker('(ASTS) cae un 5%', 'ASTS')).toBe('cae un 5%');
    });

    it('respeta una palabra inicial igual al ticker sin separador', () => {
        expect(stripLeadingTicker('ASTS cae un 5%', 'ASTS')).toBe('ASTS cae un 5%');
    });
});

describe('dedupeRepeatedHeadline', () => {
    it('colapsa un titular entero repetido (legacy: title === summary pegados)', () => {
        const once = 'Las ventas del trimestre caen con fuerza';
        expect(dedupeRepeatedHeadline(`${once} ${once}`)).toBe(once);
    });

    it('no colapsa repeticiones parciales ni titulares cortos reales', () => {
        expect(dedupeRepeatedHeadline('sube sube sube')).toBe('sube sube sube');
        expect(dedupeRepeatedHeadline('Las ventas caen y las ventas preocupan')).toBe(
            'Las ventas caen y las ventas preocupan',
        );
    });
});

describe('newsDedupeKeys', () => {
    it('genera claves de título, original y traducción normalizadas', () => {
        const keys = newsDedupeKeys({
            title: 'Apple anuncia resultados',
            original_headline: 'Apple Announces Results!',
            headline_translation: { text: 'Apple anuncia resultados' },
        });
        expect(keys).toContain('t:apple anuncia resultados');
        expect(keys).toContain('t:apple announces results');
    });

    it('la clave de URL ignora www, parámetros y barra final', () => {
        const keys = newsDedupeKeys({ url: 'https://www.example.com/noticia/?utm_source=x' });
        expect(keys).toContain('u:example.com/noticia');
    });

    it('URL inválida: usa el texto tal cual y no lanza', () => {
        const keys = newsDedupeKeys({ url: 'no-es-una-url' });
        expect(keys).toContain('u:no-es-una-url');
    });
});

describe('dedupeNewsEvents', () => {
    it('quita repeticiones por identidad conservando la primera aparición', () => {
        const first = { title: 'Apple anuncia resultados', url: 'https://a.example/1' };
        const sameTitle = { title: 'Apple anuncia resultados', url: 'https://b.example/2' };
        expect(dedupeNewsEvents([first, sameTitle])).toEqual([first]);
    });

    it('agrupa el par ES/EN del mismo medio por la traducción atribuida', () => {
        const english = {
            title: 'AST SpaceMobile launches satellite',
            headline_translation: { text: 'AST SpaceMobile lanza satélite' },
        };
        const spanish = { title: 'AST SpaceMobile lanza satélite' };
        expect(dedupeNewsEvents([english, spanish])).toEqual([english]);
    });

    it('agrupa la misma historia sindicada con prefijo ticker y sufijo fuente', () => {
        const a = { title: 'ASTS: AST SpaceMobile lanza satélite - Reuters', ticker: 'ASTS', source: 'Reuters' };
        const b = { title: 'AST SpaceMobile lanza satélite', ticker: 'ASTS', source: 'EFE' };
        const c = { title: 'AST SpaceMobile lanza satélite - EFE', ticker: 'ASTS', source: 'EFE' };
        expect(dedupeNewsEvents([a, b, c])).toEqual([a]);
    });

    it('titulares parecidos sin coincidir no se juntan', () => {
        const a = { title: 'Apple anuncia resultados trimestrales' };
        const b = { title: 'Apple anuncia resultados anuales' };
        expect(dedupeNewsEvents([a, b])).toHaveLength(2);
    });

    it('dedupeArticles aplica el mismo criterio a titulares Finnhub', () => {
        const a = { headline: 'Tesla sube', url: 'https://a.example/1' };
        const b = { headline: 'Tesla sube', url: 'https://b.example/2' };
        expect(dedupeArticles([a, b])).toEqual([a]);
    });
});

describe('excludeShownGuideNews', () => {
    it('quita de la guía la noticia ya visible en el flujo (mismo titular, otra URL)', () => {
        const shown = [{ title: 'The Duskbloods Limited Edition Nintendo Switch 2 Console Announced', url: 'https://www.vgchartz.com/article/1' }];
        const guide = [
            { id: 1, title: 'The Duskbloods Limited Edition Nintendo Switch 2 Console Announced', source_url: 'https://www.vgchartz.com/article/1' },
            { id: 2, title: 'NVIDIA presenta resultados', source_url: 'https://example.com/nvda' },
        ];
        expect(excludeShownGuideNews(guide, shown)).toEqual([guide[1]]);
    });

    it('quita por URL aunque el titular venga con otra capitalización', () => {
        const shown = [{ title: 'Otra historia', url: 'https://www.vgchartz.com/article/9/?utm_source=x' }];
        const guide = [{ id: 1, title: 'THE DUSKBLOODS LIMITED EDITION', source_url: 'https://vgchartz.com/article/9' }];
        expect(excludeShownGuideNews(guide, shown)).toEqual([]);
    });

    it('sin noticias en el flujo no filtra nada; sin guía no hay nada que filtrar', () => {
        const guide = [{ id: 1, title: 'NVIDIA presenta resultados', source_url: 'https://example.com/nvda' }];
        expect(excludeShownGuideNews(guide, [])).toEqual(guide);
        expect(excludeShownGuideNews([], [{ title: 'X', url: 'https://example.com/x' }])).toEqual([]);
    });
});

describe('orden cronológico y agrupación de reescrituras', () => {
    it('ordena por fecha descendente, no por materialidad', () => {
        const events = [
            { title: 'hace 14 min', date: '2026-12-15T12:11:00Z' },
            { title: 'hace 29 min', date: '2026-12-15T11:56:00Z' },
            { title: 'hace 37 min', date: '2026-12-15T11:48:00Z' },
            { title: 'hace 51 min', date: '2026-12-15T11:34:00Z' },
            { title: 'hace 39 min', date: '2026-12-15T11:46:00Z' },
        ];
        expect(sortNewsChronological(events).map((e) => e.title)).toEqual([
            'hace 14 min', 'hace 29 min', 'hace 37 min', 'hace 39 min', 'hace 51 min',
        ]);
    });

    it('agrupa la misma historia BN reescrita y suma cobertura', () => {
        const a = {
            title: 'Brookfield Corporation raises quarterly dividend to shareholders',
            ticker: 'BN', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-15T12:00:00Z', coverage_count: null, coverage: null,
        };
        const b = {
            title: 'Brookfield raises quarterly dividend for shareholders',
            ticker: 'BN.TO', source: 'MarketWatch', url: 'https://b.example/2',
            date: '2026-12-15T11:30:00Z', coverage_count: null, coverage: null,
        };
        const c = {
            title: 'Brookfield sells office tower in downtown Toronto',
            ticker: 'BN', source: 'Reuters', url: 'https://a.example/3',
            date: '2026-12-15T11:00:00Z', coverage_count: null, coverage: null,
        };
        const out = dedupeNewsEvents([a, b, c]);
        expect(out).toHaveLength(2);
        expect(out[0].coverage_count).toBe(2);
        expect(out[0].coverage?.[0].source).toBe('MarketWatch');
    });
});

describe('orderedDedupedNewsEvents (composición de portada y ficha)', () => {
    it('ordena cronológico y el duplicado que sobrevive es la copia más reciente', () => {
        // Entrada en orden de materialidad del backend, como llegaba a
        // la ficha: la historia repetida traía primero su copia vieja.
        const vieja = {
            title: 'ASTS: AST SpaceMobile lanza satélite - Reuters', ticker: 'ASTS', source: 'Reuters',
            url: 'https://a.example/vieja', date: '2026-12-15T10:00:00Z',
        };
        const otra = {
            title: 'AST SpaceMobile anuncia resultados trimestrales', ticker: 'ASTS', source: 'EFE',
            url: 'https://b.example/resultados', date: '2026-12-15T11:00:00Z',
        };
        const reciente = {
            title: 'AST SpaceMobile lanza satélite', ticker: 'ASTS', source: 'EFE',
            url: 'https://b.example/reciente', date: '2026-12-15T12:00:00Z',
        };
        const sinFecha = { title: 'AST SpaceMobile sin fecha', ticker: 'ASTS', source: 'EFE', url: 'https://b.example/sin-fecha', date: null };
        const out = orderedDedupedNewsEvents([vieja, otra, reciente, sinFecha]);
        expect(out.map((e) => e.url)).toEqual([
            'https://b.example/reciente', 'https://b.example/resultados', 'https://b.example/sin-fecha',
        ]);
    });
});
