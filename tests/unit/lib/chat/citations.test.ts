// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
    citationKindLabel, citationKindLabelFor, isInternalSourcePath, toChatCitations,
    toPortfolioChatCitations, sanitizePortfolioChatCitations, type ChatSource,
} from '@/lib/chat/citations';
import { asView, canonicalViewUrl, legacyResearchRedirect, viewAnchor } from '@/lib/research/research-views';
import { createTranslator } from '@/lib/i18n/translate';

describe('toChatCitations', () => {
    it('sin sources devuelve []', () => {
        expect(toChatCitations(undefined)).toEqual([]);
        expect(toChatCitations(null)).toEqual([]);
    });
    it('solo convierte tipos cita (chunks); el resto se omite', () => {
        const sources: ChatSource[] = [
            { type: 'document_chunk', id: 7, title: 'Carta Buffett 2008', page_number: 3, source_type: 'carta' },
            { type: 'portfolio', id: 1, title: 'Cartera' },
            { type: 'position', id: 2, title: 'Posición SAN' },
        ];
        expect(toChatCitations(sources)).toEqual([
            { chunk_id: 7, document: 'Carta Buffett 2008', page: 3, locator: 'document_chunk:7', source_type: 'carta' },
        ]);
    });
    it('claim_evidence usa document_chunk_id como chunk y locator propio', () => {
        const [c] = toChatCitations([{ type: 'claim_evidence', id: 99, document_chunk_id: 42, title: 'Evidencia' }]);
        expect(c.chunk_id).toBe(42);
        expect(c.locator).toBe('claim_evidence:99');
    });
    it('sin título deriva «Documento <id>»; sin nada, «Documento»', () => {
        const [a, b] = toChatCitations([
            { type: 'rag_chunk', id: 1, title: '', document_id: 55 },
            { type: 'knowledge_chunk', id: 2, title: '' },
        ]);
        expect(a.document).toBe('Documento 55');
        expect(b.document).toBe('Documento');
    });
    it('página solo si es número; source_type solo si es string', () => {
        const [c] = toChatCitations([{ type: 'document_chunk', id: 1, title: 'X', page_number: '3' as never, source_type: 5 as never }]);
        expect(c.page).toBeNull();
        expect(c.source_type).toBeNull();
    });
});

describe('toPortfolioChatCitations', () => {
    it('conserva el localizador del experto y el fragmento SQL al validar la respuesta', () => {
        const source = {
            type: 'expert_evidence', id: 'ev-2', title: 'Biblioteca', table: 'knowledge_chunks',
            url: '/knowledge?document=5', row_id: '13', library_document_id: '5',
            library_chunk_id: '13', library_chunk_index: '0',
        };
        const citations = sanitizePortfolioChatCitations(toPortfolioChatCitations([source]));
        expect(citations[0]).toMatchObject({
            locator: 'expert_evidence:ev-2',
            library_passage: { knowledge_document_id: 5, chunk_id: 13, chunk_index: 0 },
        });
        expect(toPortfolioChatCitations([{ ...source, row_id: '999' }])[0]?.library_passage).toBeUndefined();
        expect(toPortfolioChatCitations([{ ...source, retrieval_origin: 'graph' }])[0]?.library_passage).toBeUndefined();
    });
    it('deduplica por tipo:id', () => {
        const out = toPortfolioChatCitations([
            { type: 'position', id: 2, title: 'Posición SAN' },
            { type: 'position', id: 2, title: 'Posición SAN' },
        ]);
        expect(out).toHaveLength(1);
    });
    it('el mismo documento citado por varios fragmentos aparece una vez (por documento y página)', () => {
        const out = toPortfolioChatCitations([
            { type: 'document_chunk', id: 10, title: 'Carta', document_id: 5, page_number: 3 },
            { type: 'document_chunk', id: 11, title: 'Carta', document_id: 5, page_number: 3 },
            { type: 'document_chunk', id: 12, title: 'Carta', document_id: 5, page_number: 4 },
        ]);
        expect(out).toHaveLength(2);
    });
    it('dos documentos distintos con el mismo título NO se fusionan (identidad por id)', () => {
        const out = toPortfolioChatCitations([
            { type: 'document_chunk', id: 10, title: 'Informe anual', document_id: 5, page_number: 3 },
            { type: 'document_chunk', id: 11, title: 'Informe anual', document_id: 6, page_number: 3 },
        ]);
        expect(out).toHaveLength(2);
    });
    it.each([
        ['enlace interno de cartera', '/portfolio', '/portfolio'],
        ['ficha de research', '/research/MSFT', '/research/MSFT'],
        ['ficha con vista permitida', '/research/MSFT?view=thesis', '/research/MSFT?view=thesis'],
        ['vista de valoración (equipo de expertos)', '/research/BRK.B?view=valoracion', '/research/BRK.B?view=valoracion'],
        ['https externa', 'https://sec.gov/x', 'https://sec.gov/x'],
    ])('admite %s', (_e, input, expected) => {
        expect(toPortfolioChatCitations([{ type: 'position', id: 1, title: 'X', url: input }])[0].url).toBe(expected);
    });
    it.each([
        ['vista no permitida', '/research/MSFT?view=admin'],
        ['http con credenciales', 'https://user:pass@example.com/x'],
        ['esquema javascript', 'javascript:alert(1)'],
        ['URL rota', 'ht!tp://%%%'],
    ])('NO enlaza %s (procedencia sin link, nunca inventado)', (_e, input) => {
        expect(toPortfolioChatCitations([{ type: 'position', id: 1, title: 'X', url: input }])[0].url).toBeNull();
    });
    it('una fuente no-chunk conserva su título como documento y su tipo como source_type', () => {
        const [c] = toPortfolioChatCitations([{ type: 'position', id: 2, title: 'Posición SAN' }]);
        expect(c).toMatchObject({ chunk_id: 2, document: 'Posición SAN', page: null, locator: 'position:2', source_type: 'position', url: null });
    });
});

describe('isInternalSourcePath: las vistas internas abren contenido real', () => {
    it.each([
        ['financials', 'valuation', '/research/AAPL?view=valoracion&section=financieros'],
        ['thesis', 'overview', '/research/AAPL?section=tesis-actual'],
        ['seguimiento', 'documents', '/research/AAPL?view=fuentes&section=cambios'],
        ['valoracion', 'valuation', null],
    ])('admite ?view=%s, abre su pestaña y conserva la sección específica', (view, expected, redirect) => {
        const url = `/research/AAPL?view=${view}`;
        expect(asView(view)).toBe(expected);
        expect(isInternalSourcePath(url)).toBe(true);
        expect(legacyResearchRedirect('/research/AAPL', `?view=${view}`)).toBe(redirect);
        expect(toPortfolioChatCitations([{ type: 'position', id: 1, title: 'AAPL', url }])[0].url).toBe(url);
    });

    it('la vista de noticias es `noticias`, no `news` (que cae en overview sin ancla)', () => {
        expect(asView('news')).toBe('overview');
        expect(viewAnchor('news')).toBeUndefined();
        expect(isInternalSourcePath('/research/AAPL?view=news')).toBe(false);
        expect(toPortfolioChatCitations([{ type: 'news_event', id: 1, title: 'AAPL anuncia resultados', url: '/research/AAPL?view=news' }])[0].url).toBeNull();

        // `noticias` es un módulo anclado del Resumen: abre la sección de noticias.
        expect(viewAnchor('noticias')).toBe('noticias');
        expect(canonicalViewUrl('AAPL', 'noticias')).toBe('/research/AAPL?view=fuentes#noticias'); // #7299: noticias vive en la pestana Fuentes
        expect(isInternalSourcePath('/research/AAPL?view=noticias')).toBe(true);
        expect(toPortfolioChatCitations([{ type: 'news_event', id: 1, title: 'AAPL anuncia resultados', url: '/research/AAPL?view=noticias' }])[0].url).toBe('/research/AAPL?view=noticias');
    });

    it('el explorador de fragmentos de la biblioteca es una ruta interna abrible', () => {
        expect(isInternalSourcePath('/knowledge?document=42')).toBe(true);
        expect(isInternalSourcePath('/knowledge?document=0')).toBe(false);
        expect(toPortfolioChatCitations([{ type: 'knowledge_chunk', id: 1, title: 'Carta', url: '/knowledge?document=42' }])[0].url).toBe('/knowledge?document=42');
    });
});

describe('citationKindLabel / citationKindLabelFor', () => {
    const es = createTranslator('es');
    const en = createTranslator('en');
    it('traduce tipos conocidos y devuelve null en desconocidos', () => {
        expect(citationKindLabel('thesis_version:3', es)).toBe('Tesis');
        expect(citationKindLabel('knowledge_chunk:1', es)).toBe('Biblioteca');
        expect(citationKindLabel('cosa_rara:1', es)).toBeNull();
    });
    it('usa el traductor activo: el panel en inglés no muestra etiquetas en español', () => {
        expect(citationKindLabel('thesis_version:3', en)).toBe('Thesis');
        expect(citationKindLabel('financial_fact:1', en)).toBe('Financial fact');
        expect(citationKindLabel('document_chunk:1', en)).toBe('Document');
        expect(citationKindLabelFor({ locator: 'position:2', document: 'GOOGL' }, en)).toBe('Position');
    });
    it('locator de tipo desconocido no inventa etiqueta', () => {
        expect(citationKindLabelFor({ locator: 'cosa_rara:1', document: 'X' }, es)).toBeNull();
    });
    it('no repite la etiqueta si el documento ya empieza por ella', () => {
        expect(citationKindLabelFor({ locator: 'position:2', document: 'Posición GOOGL' }, es)).toBeNull();
        expect(citationKindLabelFor({ locator: 'position:2', document: 'SAN' }, es)).toBe('Posición');
    });
});

describe('toPortfolioChatCitations: degradación honesta', () => {
    it('sin sources (null/undefined) devuelve [], nunca revienta', () => {
        expect(toPortfolioChatCitations(null)).toEqual([]);
        expect(toPortfolioChatCitations(undefined)).toEqual([]);
    });

    it('sin ids de documento, la identidad para deduplicar es la URL; sin URL, el fragmento', () => {
        const a = { type: 'knowledge_chunk', id: 1, title: 'Carta', page_number: 3, url: 'https://x.test/carta' };
        const b = { type: 'knowledge_chunk', id: 2, title: 'Carta', page_number: 3, url: 'https://x.test/carta' };
        const c = { type: 'knowledge_chunk', id: 3, title: 'Carta', page_number: 3 };
        const d = { type: 'knowledge_chunk', id: 4, title: 'Carta', page_number: 3 };
        const out = toPortfolioChatCitations([a, b, c, d]);
        // a y b son el mismo documento (misma URL y página): una sola entrada.
        // c y d no comparten identidad demostrable: no se fusionan por título.
        expect(out).toHaveLength(3);
    });
});

describe('toChatCitations: claim_evidence sin chunk enlazado', () => {
    it('chunk_id queda null, no undefined', () => {
        const out = toChatCitations([{ type: 'claim_evidence', id: 9, title: 'Afirmación' }]);
        expect(out[0].chunk_id).toBeNull();
        expect(out[0].locator).toBe('claim_evidence:9');
    });
});
describe('toChatCitations / toPortfolioChatCitations: identidad y título sin datos', () => {
    it('sin título deriva «Documento <id>» del document_id; sin id, «Documento» a secas', () => {
        expect(toChatCitations([{ type: 'document_chunk', id: 1, document_id: 42 } as ChatSource])[0].document).toBe('Documento 42');
        expect(toChatCitations([{ type: 'document_chunk', id: 1 } as ChatSource])[0].document).toBe('Documento');
    });

    it('la identidad prioriza knowledge_document_id: mismo doc, mismo doc_id ajeno, una entrada', () => {
        const a = { type: 'knowledge_chunk', id: 1, title: 'Carta', page_number: 3, knowledge_document_id: 7, document_id: 100 };
        const b = { type: 'knowledge_chunk', id: 2, title: 'Carta', page_number: 3, knowledge_document_id: 7, document_id: 200 };
        expect(toPortfolioChatCitations([a, b])).toHaveLength(1);
    });
});

