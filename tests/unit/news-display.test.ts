import { describe, expect, it } from 'vitest';

import {
    dedupeArticles,
    dedupeNewsEvents,
    distinctNewsSourceCount,
    dedupeRepeatedHeadline,
    excludeShownGuideNews,
    newsDedupeKeys,
    newsDisplayTitle,
    newsGenreTier,
    newsImpactDirection,
    type NewsDedupeEvent,
    orderedDedupedNewsEvents,
    parseRelatedTickers,
    selectNewsArticles,
    singleNewsTicker,
    sortNewsChronological,
    stripLeadingTicker,
    stripSourceSuffix,
    untokenizeHeadline,
    validMaterialityScore,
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

    it('la clave de URL conserva los parámetros que identifican el artículo', () => {
        // Espejo de canonical_url_key (backend): descartar toda la query
        // fusionaba artículos distintos de medios que identifican por
        // parámetro (?id=, ?p=) y la segunda noticia desaparecía del feed.
        expect(newsDedupeKeys({ url: 'https://example.com/noticia?id=1' }))
            .toContain('u:example.com/noticia?id=1');
        expect(newsDedupeKeys({ url: 'https://example.com/noticia?id=2' }))
            .not.toContain('u:example.com/noticia?id=1');
        const a = { title: 'Primera historia del medio', url: 'https://example.com/noticia?id=1' };
        const b = { title: 'Segunda historia del medio', url: 'https://example.com/noticia?id=2' };
        expect(dedupeNewsEvents([a, b])).toEqual([a, b]);
    });

    it('la misma URL con seguimiento o parámetros reordenados es la misma noticia', () => {
        const keys = newsDedupeKeys({ url: 'https://www.example.com/noticia/?b=2&utm_source=x&id=7&fbclid=y&a=1' });
        expect(keys).toContain('u:example.com/noticia?a=1&b=2&id=7');
        expect(newsDedupeKeys({ url: 'https://example.com/noticia?id=7&a=1&b=2' }))
            .toContain('u:example.com/noticia?a=1&b=2&id=7');
    });

    it('la raíz del dominio sin parámetros no identifica ningún artículo', () => {
        expect(newsDedupeKeys({ url: 'https://example.com/' })).toEqual([]);
        expect(newsDedupeKeys({ url: 'https://www.example.com/?utm_source=x' })).toEqual([]);
        const a = { title: 'Historia enlazada a la portada', url: 'https://example.com/' };
        const b = { title: 'Otra historia enlazada a la portada', url: 'https://www.example.com/' };
        expect(dedupeNewsEvents([a, b])).toEqual([a, b]);
        // Con parámetro identificador la raíz sí identifica (WordPress ?p=).
        expect(newsDedupeKeys({ url: 'https://example.com/?p=123&utm_source=x' }))
            .toContain('u:example.com/?p=123');
        expect(newsDedupeKeys({ url: 'https://example.com/?p=124' }))
            .not.toContain('u:example.com/?p=123');
    });

    it('variantes de presentación de la misma URL comparten clave', () => {
        // Espejo de canonical_url_key (backend): el mismo artículo servido
        // como m./amp./mobile., con sufijo de formato o percent-encoded
        // re-entraba como fila nueva con el titular reescrito.
        const base = newsDedupeKeys({ url: 'https://example.com/noticia/123' });
        expect(base).toContain('u:example.com/noticia/123');
        for (const variant of [
            'https://www.example.com/noticia/123/',
            'https://m.example.com/noticia/123.html',
            'https://mobile.example.com/noticia/123.htm',
            'https://amp.example.com/noticia/123/amp',
            'https://example.com/noticia/123.amp',
            'https://example.com/noticia/123/amp.html',
            'https://example.com/noticia/123/index.html',
            'http://example.com/noticia/123?utm_source=x&fbclid=y',
        ]) {
            expect(newsDedupeKeys({ url: variant })).toContain('u:example.com/noticia/123');
        }
        expect(newsDedupeKeys({ url: 'https://example.com/noticia%20uno' }))
            .toContain('u:example.com/noticia uno');
        // «m.com» es un dominio registrable, no presentación de «com».
        expect(newsDedupeKeys({ url: 'https://m.com/noticia/1' }))
            .toContain('u:m.com/noticia/1');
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

    it('misma URL variante atribuida a otro ticker es la misma noticia', () => {
        // Historia de dos empresas ingerida una vez por empresa, con el
        // titular reescrito y la URL en presentación móvil: identidad
        // exacta sin ámbito de ticker (espejo del backend).
        const a = {
            title: 'NVIDIA y Microsoft expanden su alianza en la nube',
            url: 'https://example.com/noticia/alianza-123',
            ticker: 'NVDA', source: 'Reuters', date: '2026-12-18T08:00:00Z',
        };
        const b = {
            title: 'Azure crece con nuevas regiones anunciadas hoy',
            url: 'https://m.example.com/noticia/alianza-123.html?utm_source=feed',
            ticker: 'MSFT', source: 'EFE', date: '2026-12-18T07:00:00Z',
        };
        expect(dedupeNewsEvents([a, b])).toEqual([a]);
        // Parámetro identificador distinto entre tickers no junta.
        const c = { ...b, url: 'https://example.com/noticia?id=2' };
        const d = { ...a, url: 'https://example.com/noticia?id=1' };
        expect(dedupeNewsEvents([d, c])).toHaveLength(2);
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
        const out = dedupeNewsEvents<NewsDedupeEvent>([a, b, c]);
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

describe('dedupe general: titular, URL y contenido (FirstNet ASTS)', () => {
    const firstNetSummary =
        'AST SpaceMobile and AT&T announced that FirstNet first responders will gain satellite coverage ' +
        'through the AST SpaceMobile constellation, extending broadband connectivity to remote areas ' +
        'where terrestrial networks do not reach during emergencies and natural disasters nationwide.';

    it('agrupa la republicación del mismo medio días después con titular truncado y sin ticker en una copia', () => {
        const reciente = {
            title: 'AST SpaceMobile and AT&T bring FirstNet satellite coverage to first responders',
            ticker: 'ASTS', source: 'GlobeNewswire', url: 'https://a.example/firstnet-1',
            date: '2026-12-17T10:00:00Z',
        };
        const republicada = {
            title: 'AST SpaceMobile and AT&T bring FirstNet satellite coverage…',
            ticker: null, source: 'GlobeNewswire', url: 'https://a.example/firstnet-2',
            date: '2026-12-14T10:00:00Z',
        };
        const otra = {
            title: 'AST SpaceMobile launches BlueBird satellite from Cape Canaveral',
            ticker: 'ASTS', source: 'GlobeNewswire', url: 'https://a.example/bluebird',
            date: '2026-12-16T10:00:00Z',
        };
        const out = orderedDedupedNewsEvents([republicada, otra, reciente]);
        // Cronológico estricto y sobrevive la copia más reciente.
        expect(out.map((e) => e.url)).toEqual(['https://a.example/firstnet-1', 'https://a.example/bluebird']);
    });

    it('agrupa por contenido idéntico aunque el titular venga reescrito y la URL sea otra', () => {
        const a = {
            title: 'FirstNet responders get satellite backup via AST SpaceMobile',
            ticker: 'ASTS', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T09:00:00Z', summary: firstNetSummary,
        };
        const b = {
            title: 'AT&T taps AST SpaceMobile constellation for emergency network',
            ticker: 'ASTS', source: 'MarketWatch', url: 'https://b.example/2',
            date: '2026-12-17T08:00:00Z', summary: firstNetSummary,
        };
        expect(dedupeNewsEvents([a, b])).toEqual([a]);
    });

    it('agrupa por contenido truncado (contención) aunque cambien titular y fuente', () => {
        const a = {
            title: 'FirstNet satellite coverage announced for responders',
            ticker: 'ASTS', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T09:00:00Z', summary: firstNetSummary,
        };
        const b = {
            title: 'Emergency network gains space-based broadband link',
            ticker: null, source: 'EFE', url: 'https://b.example/2',
            date: '2026-12-16T09:00:00Z',
            summary: firstNetSummary.split(' ').slice(0, 30).join(' '),
        };
        expect(dedupeNewsEvents([a, b])).toEqual([a]);
    });

    it('envoltorio de sindicación: prefijo ticker sin declarar y sufijo fuente con variante de dominio', () => {
        const a = {
            title: 'ASTS: AST SpaceMobile expands FirstNet coverage - GlobeNewswire',
            ticker: null, source: 'Yahoo Finance', url: 'https://a.example/1',
        };
        const b = {
            title: 'AST SpaceMobile expands FirstNet coverage',
            ticker: 'ASTS', source: 'globenewswire.com', url: 'https://b.example/2',
        };
        expect(dedupeNewsEvents([a, b])).toEqual([a]);
    });

    it('la URL amp y la canónica son la misma noticia', () => {
        const a = { title: 'Titular uno distinto', url: 'https://www.example.com/noticia/123/amp?utm_source=x' };
        const b = { title: 'Titular dos distinto', url: 'https://example.com/noticia/123/' };
        expect(dedupeNewsEvents([a, b])).toEqual([a]);
        expect(newsDedupeKeys(a)).toContain('u:example.com/noticia/123');
    });

    it('no junta notas distintas del mismo medio con boilerplate compartido', () => {
        const boilerplate =
            'AST SpaceMobile Inc the company building the first and only space based cellular broadband ' +
            'network accessible directly by everyday smartphones today announced ';
        const a = {
            title: 'AST SpaceMobile announces FirstNet agreement with AT&T',
            ticker: 'ASTS', source: 'GlobeNewswire', url: 'https://a.example/1',
            date: '2026-12-17T09:00:00Z',
            summary: `${boilerplate}an agreement to provide FirstNet satellite coverage for first responders across rural counties and disaster zones.`,
        };
        const b = {
            title: 'AST SpaceMobile announces quarterly revenue and satellite launch schedule',
            ticker: 'ASTS', source: 'GlobeNewswire', url: 'https://a.example/2',
            date: '2026-12-17T08:00:00Z',
            summary: `${boilerplate}quarterly revenue results and an updated launch schedule for the next BlueBird satellites from Cape Canaveral spaceport.`,
        };
        expect(dedupeNewsEvents([a, b])).toHaveLength(2);
    });

    it('un resumen genérico corto idéntico no es identidad', () => {
        const a = { title: 'AST SpaceMobile sube tras el acuerdo FirstNet', summary: 'La acción sube con fuerza hoy.' };
        const b = { title: 'AST SpaceMobile sube tras lanzar un satélite', summary: 'La acción sube con fuerza hoy.' };
        expect(dedupeNewsEvents([a, b])).toHaveLength(2);
    });

    it('la guía no repite lo del flujo ni se repite consigo misma', () => {
        const shown = [{
            title: 'AST SpaceMobile expands FirstNet coverage nationwide',
            ticker: 'ASTS', source: 'GlobeNewswire', url: 'https://a.example/1',
            date: '2026-12-17T09:00:00Z', summary: firstNetSummary,
        }];
        const guide = [
            { id: 1, title: 'ASTS: AST SpaceMobile expands FirstNet coverage nationwide - GlobeNewswire', source_url: 'https://b.example/9', source: 'GlobeNewswire', date: '2026-12-17T09:05:00Z' },
            { id: 2, title: 'AST SpaceMobile firma un acuerdo comercial en Europa', source_url: 'https://b.example/10', source: 'EFE', date: '2026-12-17T08:00:00Z' },
            { id: 3, title: 'AST SpaceMobile firma un acuerdo comercial en Europa', source_url: 'https://b.example/11', source: 'EFE', date: '2026-12-17T07:00:00Z' },
        ];
        expect(excludeShownGuideNews(guide, shown).map((g) => g.id)).toEqual([2]);
    });

    it('dedupeArticles usa resumen y fuente de Finnhub', () => {
        const a = {
            headline: 'FirstNet responders get satellite backup', url: 'https://a.example/1',
            summary: firstNetSummary, source: 'Reuters', datetime: 1765962000,
        };
        const b = {
            headline: 'AT&T taps constellation for emergency network', url: 'https://b.example/2',
            summary: firstNetSummary, source: 'MarketWatch', datetime: 1765958400,
        };
        expect(dedupeArticles([a, b])).toEqual([a]);
    });
});

describe('dedupe transitivo: la copia absorbida sigue identificando la historia', () => {
    it('cadena exacta sin contrato coverage: C idéntica a B absorbida no se pinta', () => {
        const a = {
            title: 'Acme wins satellite contract for rural broadband network',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z',
        };
        const b = {
            title: 'Acme wins satellite contract for rural broadband',
            ticker: 'ACME', source: 'Yahoo', url: 'https://b.example/2',
            date: '2026-12-17T09:00:00Z',
        };
        const c = { ...b, source: 'MarketWatch', url: 'https://c.example/3', date: '2026-12-15T09:00:00Z' };
        expect(dedupeNewsEvents([a, b, c])).toEqual([a]);
    });

    it('la URL de una copia en coverage absorbe su republicación con titular nuevo', () => {
        const a = {
            title: 'Acme wins satellite contract for rural broadband network expansion',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z', coverage_count: 2,
            coverage: [{
                source: 'Yahoo', url: 'https://yahoo.example/story-1',
                title: 'Acme satellite deal brings broadband to rural towns',
            }],
        };
        const c = {
            title: 'Quarterly outlook raised after strong demand across regions',
            ticker: 'ACME', source: 'Yahoo',
            url: 'https://www.yahoo.example/story-1?utm_source=feed',
            date: '2026-12-14T10:00:00Z',
        };
        // Fixture tipado con el contrato del evento: `c` no trae
        // coverage_count y sin el genérico la unión no lo expone.
        const out = dedupeNewsEvents<NewsDedupeEvent>([a, c]);
        expect(out).toHaveLength(1);
        expect(out[0].coverage_count).toBe(3);
    });

    it('reescritura desde el titular absorbido en coverage, lejos del representante', () => {
        const a = {
            title: 'Acme wins satellite contract for rural broadband network expansion',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z', coverage_count: 2,
            coverage: [{
                source: 'Yahoo', url: 'https://yahoo.example/story-1',
                title: 'Acme satellite deal brings broadband to rural towns',
            }],
        };
        const c = {
            title: 'Acme satellite deal brings broadband to rural communities',
            ticker: 'ACME', source: 'MarketWatch', url: 'https://c.example/3',
            date: '2026-12-16T10:00:00Z',
        };
        expect(dedupeNewsEvents([a, c])).toHaveLength(1);
    });

    it('cadena de reescrituras A~B~C: C se parece a B absorbida, ya no a A', () => {
        const a = {
            title: 'Acme wins satellite contract rural broadband network expansion',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z',
        };
        const b = {
            title: 'Acme wins satellite contract rural broadband towns schools',
            ticker: 'ACME', source: 'Yahoo', url: 'https://b.example/2',
            date: '2026-12-17T09:00:00Z',
        };
        const c = {
            title: 'Acme satellite contract rural broadband towns schools hospitals',
            ticker: 'ACME', source: 'MarketWatch', url: 'https://c.example/3',
            date: '2026-12-17T08:00:00Z',
        };
        expect(dedupeNewsEvents([a, b, c])).toEqual([a]);
    });

    it('coverage no junta historias distintas ni la raíz del dominio identifica', () => {
        const a = {
            title: 'Acme wins satellite contract for rural broadband network expansion',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z', coverage_count: 2,
            coverage: [{ source: 'Yahoo', url: 'https://yahoo.example/', title: 'Acme satellite deal' }],
        };
        const c = {
            title: 'Quarterly outlook raised after strong demand across regions',
            ticker: 'ACME', source: 'Yahoo', url: 'https://yahoo.example/',
            date: '2026-12-17T09:00:00Z',
        };
        expect(dedupeNewsEvents([a, c])).toHaveLength(2);
    });
});

describe('dedupe puente: una copia casa con dos representantes visibles', () => {
    it('URL de una historia y titular de la otra funden ambos grupos', () => {
        const a = {
            title: 'Acme wins satellite contract rural broadband network',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z', coverage_count: 1, coverage: [],
        };
        const b = {
            title: 'Acme quarterly outlook raised strong demand regions',
            ticker: 'ACME', source: 'Yahoo', url: 'https://b.example/2',
            date: '2026-12-17T09:00:00Z', coverage_count: 2,
            coverage: [{
                source: 'MarketWatch', url: 'https://mw.example/2',
                title: 'Acme outlook raised on strong regional demand',
            }],
        };
        const bridge = {
            title: b.title, ticker: 'ACME', source: 'GlobeNewswire',
            url: 'https://www.a.example/1?utm_source=feed',
            date: '2026-12-17T08:00:00Z',
        };
        const out = dedupeNewsEvents<NewsDedupeEvent>([a, b, bridge]);
        expect(out).toHaveLength(1);
        expect(out[0]).toBe(a);
        // Representante + grupo fundido (2) + copia puente.
        expect(out[0].coverage_count).toBe(4);
        expect(out[0].coverage?.map((entry) => entry.url)).toEqual([
            'https://b.example/2',
            'https://mw.example/2',
            'https://www.a.example/1?utm_source=feed',
        ]);
    });

    it('reescritura puente por firma funde ambas, y sin puente no sobreagrupa', () => {
        const a = {
            title: 'Acme wins satellite contract rural broadband network',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-17T10:00:00Z',
        };
        const b = {
            title: 'Acme expands fiber coverage schools clinics hospitals',
            ticker: 'ACME', source: 'Yahoo', url: 'https://b.example/2',
            date: '2026-12-17T09:00:00Z',
        };
        const bridge = {
            title: 'Acme wins satellite contract rural broadband fiber coverage schools clinics hospitals',
            ticker: 'ACME', source: 'MarketWatch', url: 'https://c.example/3',
            date: '2026-12-17T08:00:00Z',
        };
        expect(dedupeNewsEvents([a, b, bridge])).toEqual([a]);
        const distinct = {
            title: 'Acme board approves share repurchase program investors',
            ticker: 'ACME', source: 'Reuters', url: 'https://d.example/4',
            date: '2026-12-17T07:00:00Z',
        };
        expect(dedupeNewsEvents([a, b, distinct])).toHaveLength(3);
    });
});


describe('selectNewsArticles: jerarquía de cartera (Inicio/Hoy)', () => {
    const art = (related: string, datetime: number, headline: string, url: string) => ({
        related, datetime, headline, url, source: 'Reuters',
        summary: `${headline}: ${url} detailed reporting with specific figures, named executives, regional context and market reaction for this particular announcement.`,
    });

    it('deduplica antes de cortar y ninguna empresa de cartera queda fuera', () => {
        const nvda = Array.from({ length: 6 }, (_, i) => art(
            'NVDA', 1_700_000_000 - i * 60,
            `NVIDIA update ${i} on data center demand and supply`,
            `https://news.example/nvda-${i}`,
        ));
        // Duplicada de la primera NVDA por otro agregador (URL con utm).
        const dup = { ...nvda[0], url: 'https://www.news.example/nvda-0?utm_source=feed', source: 'Yahoo' };
        const ibe = art(
            'IBE.MC', 1_699_900_000,
            'Iberdrola firma un acuerdo solar de largo plazo en España',
            'https://news.example/ibe-1',
        );
        const selected = selectNewsArticles([...nvda, dup, ibe], ['IBE.MC', 'NVDA'], 6);
        expect(selected).toHaveLength(6);
        expect(selected.some((a) => a.related === 'IBE.MC')).toBe(true);
        expect(selected.filter((a) => a.url.includes('nvda-0'))).toHaveLength(1);
    });

    it('sin símbolos, cronológico estricto tras deduplicar', () => {
        const a = art('', 100, 'Markets rise on inflation data', 'https://news.example/a');
        const b = art('', 300, 'Stocks climb after jobs report', 'https://news.example/b');
        expect(selectNewsArticles([a, b], undefined, 6).map((x) => x.url))
            .toEqual(['https://news.example/b', 'https://news.example/a']);
    });
});

describe('jerarquía editorial: hecho > analista/rumor > opinión/lista (Hoy/Inicio)', () => {
    const body =
        'The agreement expands satellite coverage for first responders using direct to cell ' +
        'technology across rural areas during emergencies and natural disasters nationwide this year.';

    it('clasifica el género por el titular, como el backend', () => {
        expect(newsGenreTier('Iberdrola firma un acuerdo solar en España')).toBe(0);
        expect(newsGenreTier('NVDA analyst raises price target ahead of earnings')).toBe(1);
        expect(newsGenreTier('NVDA reportedly considering a major acquisition')).toBe(1);
        expect(newsGenreTier('5 stocks to buy right now')).toBe(2);
        expect(newsGenreTier('Why I sold NVDA after the headlines')).toBe(2);
        // La nota con el hecho duro declarado no es solo analista.
        expect(newsGenreTier('NVDA reports earnings and cuts guidance')).toBe(0);
    });

    it('la opinión republicada después no tapa el hecho de la misma historia', () => {
        const opinion = {
            headline: 'Why I am buying AST SpaceMobile after the FirstNet satellite deal',
            url: 'https://a.example/opinion', source: 'Motley Fool',
            summary: body, related: 'ASTS', datetime: 1_700_000_100,
        };
        const hecho = {
            headline: 'AT&T and AST SpaceMobile expand FirstNet satellite coverage nationwide',
            url: 'https://b.example/hecho', source: 'Reuters',
            summary: body, related: 'T', datetime: 1_700_000_000,
        };
        const out = dedupeArticles([opinion, hecho]);
        expect(out).toHaveLength(1);
        expect(out[0].url).toBe('https://b.example/hecho');
    });

    it('en Hoy el hueco de cada símbolo lo ocupa el hecho, no la lista de hoy', () => {
        const lista = {
            headline: '5 stocks to buy right now for earnings growth',
            url: 'https://a.example/lista', source: 'Motley Fool',
            summary: 'A list mentioning NVDA among other names for the month ahead in detail.',
            related: 'NVDA', datetime: 1_700_000_200,
        };
        const hecho = {
            headline: 'NVIDIA reports earnings and raises guidance for the year',
            url: 'https://b.example/resultados', source: 'Reuters',
            summary: 'NVIDIA reported quarterly earnings above estimates and raised guidance.',
            related: 'NVDA', datetime: 1_700_000_000,
        };
        const ibe = {
            headline: 'Iberdrola firma un acuerdo solar de largo plazo en España',
            url: 'https://c.example/ibe', source: 'EFE',
            summary: 'Iberdrola firmó un acuerdo solar de largo plazo con clientes industriales.',
            related: 'IBE.MC', datetime: 1_699_900_000,
        };
        // Dos huecos, dos empresas: antes entraban la lista (más
        // reciente) e Iberdrola y el hecho NVDA quedaba fuera.
        const selected = selectNewsArticles([lista, hecho, ibe], ['NVDA', 'IBE.MC'], 2);
        expect(selected.map((a) => a.url).sort()).toEqual([
            'https://b.example/resultados', 'https://c.example/ibe',
        ]);
    });
});

describe('related como lista del agregador: atribución, dedupe y selección', () => {
    it('parsea la lista y descarta basura sin inventar símbolos', () => {
        expect(parseRelatedTickers('AAPL,MSFT')).toEqual(['AAPL', 'MSFT']);
        expect(parseRelatedTickers(' ibe.mc ; AAPL, ibe.mc, , <b> ')).toEqual(['IBE.MC', 'AAPL']);
        expect(parseRelatedTickers('')).toEqual([]);
        expect(parseRelatedTickers(null)).toEqual([]);
    });

    it('la selección atribuye la historia a la empresa pedida dentro de la lista', () => {
        const historia = {
            headline: 'Apple and Microsoft report earnings and raise guidance',
            url: 'https://a.example/earnings', source: 'Reuters',
            summary: 'Both companies reported quarterly earnings above estimates this week.',
            related: 'MSFT,AAPL', datetime: 1_700_000_000,
        };
        const generica = {
            headline: 'Apple shares edge higher on Tuesday',
            url: 'https://a.example/generic', source: 'Reuters',
            summary: 'Apple shares were little changed in early trading on Tuesday.',
            related: 'AAPL', datetime: 1_700_000_100,
        };
        // Un hueco y AAPL primero en cartera: entra el hecho atribuido a
        // AAPL aunque `related` traiga MSFT delante y sea más antiguo que
        // el genérico (rango material dentro del género).
        const selected = selectNewsArticles([generica, historia], ['AAPL', 'MSFT'], 1);
        expect(selected.map((a) => a.url)).toEqual(['https://a.example/earnings']);
    });

    it('dedupe ancla la reescritura aunque las copias traigan listas distintas', () => {
        const a = {
            headline: 'Acme expands satellite coverage for emergency responders nationwide',
            url: 'https://a.example/1', source: 'Reuters', related: 'ACME,GLBX',
            summary: 'Acme said the network will cover rural areas during emergencies.',
            datetime: 1_700_000_100,
        };
        const b = {
            headline: 'Acme satellite coverage expands emergency responders nationwide',
            url: 'https://b.example/2', source: 'Yahoo', related: 'GLBX',
            summary: 'The network will cover rural areas during emergencies, Acme said.',
            // Diez días después: fuera de la ventana semanal, solo el
            // ancla de ticker compartido (GLBX en ambas listas) agrupa.
            datetime: 1_699_136_000,
        };
        expect(dedupeArticles([a, b])).toHaveLength(1);
    });

    it('clasifica el género en español como el backend', () => {
        expect(newsGenreTier('Por qué vendería Acme tras los resultados')).toBe(2);
    });
});

describe('dedupe: cifras de la historia agrupada y atribución en cobertura', () => {
    it('la copia material absorbida manda en materialidad/impacto/revisión, no la republicación reciente', () => {
        const reciente = {
            title: 'Acme signs satellite coverage agreement for emergency responders',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/1',
            date: '2026-12-18T12:00:00Z', coverage_count: null, coverage: null, summary: 'The agreement expands satellite coverage for first responders using direct to cell technology across rural areas during emergencies and natural disasters nationwide this year.',
            materiality_score: 5, impact_direction: 'neutral', requires_update: false,
        };
        const material = {
            title: 'Acme satellite agreement expands emergency responder coverage',
            ticker: 'GLBX', source: 'EFE', url: 'https://b.example/2',
            date: '2026-12-17T12:00:00Z', coverage_count: null, coverage: null, summary: 'The agreement expands satellite coverage for first responders using direct to cell technology across rural areas during emergencies and natural disasters nationwide this year.',
            materiality_score: 9, impact_direction: 'positive', requires_update: true,
        };
        const out = dedupeNewsEvents<NewsDedupeEvent>([reciente, material]);
        expect(out).toHaveLength(1);
        expect(out[0].materiality_score).toBe(9);
        expect(out[0].impact_direction).toBe('positive');
        expect(out[0].requires_update).toBe(true);
        // La atribución de la copia absorbida (el socio) no desaparece.
        expect(out[0].coverage?.[0].ticker).toBe('GLBX');
    });

    it('impacto mixto si las copias del mismo género discrepan; la opinión no tiñe el hecho', () => {
        const hecho = {
            title: 'Acme reports earnings and cuts guidance for the year',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/earnings',
            date: '2026-12-18T12:00:00Z', coverage_count: null, coverage: null, summary: 'Acme reported quarterly earnings below estimates and cut its full year guidance citing weaker demand across its main markets during the second half of the year.',
            materiality_score: 8, impact_direction: 'negative', requires_update: true,
        };
        const opinion = {
            title: 'Why I am buying Acme after the earnings guidance headlines',
            ticker: 'ACME', source: 'Motley Fool', url: 'https://b.example/opinion',
            date: '2026-12-18T13:00:00Z', coverage_count: null, coverage: null, summary: 'Acme reported quarterly earnings below estimates and cut its full year guidance citing weaker demand across its main markets during the second half of the year.',
            materiality_score: 2, impact_direction: 'positive', requires_update: false,
        };
        const out = dedupeNewsEvents<NewsDedupeEvent>([opinion, hecho]);
        expect(out).toHaveLength(1);
        expect(out[0].title).toBe(hecho.title);
        expect(out[0].impact_direction).toBe('negative');
        expect(out[0].materiality_score).toBe(8);
    });
});

describe('clúster coherente: género, tipo y atribución (re-test 2026-12-18)', () => {
    it('clasifica opinión las formas que el backend y Alertas ya capaban', () => {
        // Espejo incompleto: «bull case», «screaming buy», «don't buy»,
        // «avoid the stock», «looks expensive», «more room to run»,
        // «why the stock could…» y «oportunidad de compra» eran hecho
        // (tier 0) en Noticias y opinión baja en Alertas.
        for (const headline of [
            'The bull case for AST SpaceMobile after FirstNet',
            'ASTS is a screaming buy after the satellite deal',
            "Don't buy AST SpaceMobile stock here",
            'Avoid AST SpaceMobile stock after the run',
            'AST SpaceMobile stock looks expensive now',
            'AST SpaceMobile has more room to run',
            'Why AST SpaceMobile stock could double',
            'AST SpaceMobile, oportunidad de compra tras FirstNet',
            'Es momento de comprar AST SpaceMobile',
        ]) {
            expect(newsGenreTier(headline), headline).toBe(2);
        }
        expect(newsGenreTier(
            'AST SpaceMobile and AT&T expand FirstNet satellite coverage',
        )).toBe(0);
    });

    it('la opinión «bull case» republicada no tapa ni tiñe el hecho', () => {
        const body = 'The agreement expands satellite coverage for first responders '
            + 'using direct to cell technology across rural areas during emergencies.';
        const opinion = {
            title: 'The bull case for AST SpaceMobile FirstNet satellite coverage',
            ticker: 'ASTS', source: 'Motley Fool', url: 'https://a.example/opinion',
            date: '2026-12-18T12:00:00Z', summary: body,
            materiality_score: 2, impact_direction: 'positive',
            event_type: 'contract', coverage_count: null, coverage: null,
        };
        const hecho = {
            title: 'AST SpaceMobile and AT&T expand FirstNet satellite coverage',
            ticker: 'ASTS', source: 'Reuters', url: 'https://b.example/hecho',
            date: '2026-12-18T11:00:00Z', summary: body,
            materiality_score: 9, impact_direction: 'negative',
            event_type: 'contract', coverage_count: null, coverage: null,
        };
        const out = dedupeNewsEvents<NewsDedupeEvent>([opinion, hecho]);
        expect(out).toHaveLength(1);
        expect(out[0].url).toBe('https://b.example/hecho');
        expect(out[0].impact_direction).toBe('negative');
        expect(out[0].coverage_count).toBe(2);
    });

    it('tipo del clúster: compartido se sirve, en desacuerdo genérico', () => {
        const subida = {
            title: 'Acme price target raised by analysts after channel checks',
            ticker: 'ACME', source: 'Reuters', url: 'https://a.example/pt-up',
            date: '2026-12-18T12:00:00Z', materiality_score: 6,
            impact_direction: 'positive', event_type: 'contract',
            coverage_count: null, coverage: null,
        };
        const bajada = {
            title: 'Acme price target lowered by analysts after channel checks',
            ticker: 'ACME', source: 'Yahoo', url: 'https://b.example/pt-down',
            date: '2026-12-18T11:00:00Z', materiality_score: 4,
            impact_direction: 'negative', event_type: 'regulatory',
            coverage_count: null, coverage: null,
        };
        const out = dedupeNewsEvents<NewsDedupeEvent>([subida, bajada]);
        expect(out).toHaveLength(1);
        expect(out[0].impact_direction).toBe('mixed');
        // «Mixto · Contrato» atribuía el conjunto a una sola copia.
        expect(out[0].event_type).toBe('general_news');
        const acuerdo = dedupeNewsEvents<NewsDedupeEvent>([
            subida, { ...bajada, event_type: 'contract' },
        ]);
        expect(acuerdo[0].event_type).toBe('contract');
    });

    it('dedupeArticles conserva la atribución de la copia absorbida', () => {
        const body = 'The agreement expands satellite coverage for first responders '
            + 'using direct to cell technology across rural areas during emergencies.';
        const reciente = {
            headline: 'AT&T and AST SpaceMobile expand FirstNet satellite coverage',
            url: 'https://a.example/reciente', source: 'Reuters', summary: body,
            related: 'T', datetime: 1_700_000_100,
        };
        const absorbida = {
            headline: 'AST SpaceMobile brings FirstNet satellite coverage to responders',
            url: 'https://b.example/absorbida', source: 'Yahoo', summary: body,
            related: 'ASTS', datetime: 1_700_000_000,
        };
        const out = dedupeArticles([reciente, absorbida]);
        expect(out).toHaveLength(1);
        // Sin la unión, la historia salía de la cola ASTS en Inicio
        // porque el representante solo declaraba el socio (T).
        expect(parseRelatedTickers(out[0].related)).toEqual(['T', 'ASTS']);
        const selected = selectNewsArticles(
            [reciente, absorbida], ['ASTS'], 1);
        expect(selected).toHaveLength(1);
        expect(selected[0].url).toBe('https://a.example/reciente');
    });
});

describe('chips de noticias solo con dato trazable', () => {
    it('singleNewsTicker: una lista de relacionados no acredita principal', () => {
        expect(singleNewsTicker('asts')).toBe('ASTS');
        expect(singleNewsTicker('BRK/B')).toBe('BRK/B');
        expect(singleNewsTicker('AAPL,MSFT')).toBeNull();
        expect(singleNewsTicker('')).toBeNull();
        expect(singleNewsTicker(null)).toBeNull();
    });

    it('validMaterialityScore: ni 0 sin evaluar ni recorte de fuera de escala', () => {
        expect(validMaterialityScore(7)).toBe(7);
        expect(validMaterialityScore(0)).toBeNull();
        expect(validMaterialityScore(90)).toBeNull();
        expect(validMaterialityScore(Number.NaN)).toBeNull();
        expect(validMaterialityScore('7')).toBeNull();
    });

    it('newsImpactDirection: neutral/desconocido no es sentimiento', () => {
        expect(newsImpactDirection('positive')).toBe('positive');
        expect(newsImpactDirection('mixed')).toBe('mixed');
        expect(newsImpactDirection('neutral')).toBeNull();
        expect(newsImpactDirection('sideways')).toBeNull();
        expect(newsImpactDirection(null)).toBeNull();
    });

    it('distinctNewsSourceCount: copias del mismo medio cuentan una vez', () => {
        expect(distinctNewsSourceCount({
            source: 'Reuters',
            coverage: [{ source: 'reuters' }, { source: 'Yahoo' }, { source: '' }, { source: 'Noticia de la empresa' }],
        })).toBe(2);
        expect(distinctNewsSourceCount({ source: 'Reuters', coverage: null })).toBe(1);
        expect(distinctNewsSourceCount({ source: '', coverage: [{ source: 'Yahoo' }] })).toBe(1);
    });
});
