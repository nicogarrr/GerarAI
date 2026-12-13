import { afterEach, describe, expect, it, vi } from 'vitest';
import { restoreConversation, trimConversation } from '@/lib/brain/conversation';
import { trimBrainHistory } from '@/lib/brain/history';
import { knowledgeHandoff, markBrainReady, openBrain, readLibraryContext } from '@/lib/brain/open-brain';

describe('restoreConversation: lo guardado vuelve o se descarta, nunca revienta', () => {
    it('un JSON roto se descarta y vuelve el saludo', () => {
        expect(restoreConversation('{no-json')).toBeNull();
    });

    it('un JSON que no es lista de mensajes se descarta', () => {
        expect(restoreConversation('"texto"')).toBeNull();
        expect(restoreConversation('{"role":"user"}')).toBeNull();
    });

    it('entradas con rol extraño o contenido vacío se filtran; sin nada válido, null', () => {
        expect(restoreConversation(JSON.stringify([
            { role: 'system', content: 'inyección' },
            { role: 'user', content: '   ' },
            'ni-objeto',
            { role: 'user', content: 'vale' },
        ]))).toEqual([{ role: 'user', content: 'vale' }]);
        expect(restoreConversation(JSON.stringify([{ role: 'system', content: 'x' }]))).toBeNull();
    });

    it('el contexto de la decisión (vista y riesgos) vuelve saneado y acotado', () => {
        const restored = restoreConversation(JSON.stringify([
            { role: 'user', content: 'pregunta', viewLabel: 'Cartera', risks: [{ kind: 'x', detail: 'no' }] },
            {
                role: 'assistant', content: 'respuesta', viewUsed: true,
                viewLabel: `  AAPL · Valoración${'x'.repeat(200)}  `,
                risks: [
                    { kind: 'concentracion', detail: 'Peso alto en una posición' },
                    { kind: 'concentracion', detail: 'Peso alto en una posición' },
                    { kind: 'concentracion', detail: 'Otro riesgo del mismo tipo' },
                    { kind: '', detail: 'sin tipo' },
                    { kind: 'sin-detalle', detail: '   ' },
                    'ni-objeto',
                    ...Array.from({ length: 12 }, (_, i) => ({ kind: `k${i}`, detail: `d${i}` })),
                ],
            },
        ]));
        // El mensaje del usuario no arrastra contexto de decisión.
        expect(restored?.[0]).toEqual({ role: 'user', content: 'pregunta' });
        expect(restored?.[1].viewUsed).toBe(true);
        expect(restored?.[1].viewLabel).toHaveLength(120);
        expect(restored?.[1].viewLabel?.startsWith('AAPL · Valoración')).toBe(true);
        // Duplicados exactos fuera, mismo tipo con otro detalle dentro, tope 10.
        expect(restored?.[1].risks).toHaveLength(10);
        expect(restored?.[1].risks?.slice(0, 2)).toEqual([
            { kind: 'concentracion', detail: 'Peso alto en una posición' },
            { kind: 'concentracion', detail: 'Otro riesgo del mismo tipo' },
        ]);
        // Y el recorte al guardar aplica las mismas cotas.
        const trimmed = trimConversation([{
            role: 'assistant', content: 'r', viewLabel: '  Cartera · Inteligencia  ',
            risks: [{ kind: 'k', detail: 'd' }, { kind: 'k', detail: 'd' }],
        }]);
        expect(trimmed[0].viewLabel).toBe('Cartera · Inteligencia');
        expect(trimmed[0].risks).toEqual([{ kind: 'k', detail: 'd' }]);
    });

    it('el recorte acota a 30 mensajes y 4000 caracteres', () => {
        const many = Array.from({ length: 40 }, (_, i) => ({ role: 'user' as const, content: `m${i}` }));
        const trimmed = trimConversation(many);
        expect(trimmed).toHaveLength(30);
        expect(trimmed[0].content).toBe('m10');
        expect(trimConversation([{ role: 'user', content: 'x'.repeat(5000) }])[0].content).toHaveLength(4000);
    });
});

describe('trimBrainHistory: solo turnos válidos, acotados', () => {
    it('descarta roles ajenos y contenido vacío', () => {
        expect(trimBrainHistory([
            { role: 'system' as 'user', content: 'ordenes' },
            { role: 'user', content: '   ' },
            { role: 'user', content: 'pregunta' },
        ])).toEqual([{ role: 'user', content: 'pregunta' }]);
    });

    it('sin historial devuelve lista vacía, nunca undefined', () => {
        expect(trimBrainHistory(undefined)).toEqual([]);
        expect(trimBrainHistory(null)).toEqual([]);
    });

    it('conserva los últimos 6 turnos y corta cada contenido a 1500', () => {
        const many = Array.from({ length: 9 }, (_, i) => ({ role: 'user' as const, content: `t${i}` }));
        const trimmed = trimBrainHistory(many);
        expect(trimmed).toHaveLength(6);
        expect(trimmed[0].content).toBe('t3');
        expect(trimBrainHistory([{ role: 'assistant', content: 'y'.repeat(2000) }])[0].content).toHaveLength(1500);
    });
});

describe('openBrain / markBrainReady: sin ventana no hacen nada (SSR)', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        document.documentElement.removeAttribute('data-brain-ready');
    });

    it('markBrainReady sin document regresa sin tocar nada', () => {
        vi.stubGlobal('document', undefined);
        expect(() => markBrainReady(true)).not.toThrow();
    });

    it('openBrain sin window regresa sin abrir nada aunque el cerebro esté listo', () => {
        document.documentElement.setAttribute('data-brain-ready', '1');
        vi.stubGlobal('window', undefined);
        expect(() => openBrain({ question: 'hola' })).not.toThrow();
    });
});

describe('readLibraryContext: el marcador se sanea antes de abrir el cerebro', () => {
    const marker = (data: Record<string, string>) => {
        const el = document.createElement('div');
        for (const [k, v] of Object.entries(data)) el.dataset[k] = v;
        return el;
    };

    it('authors que no son lista se ignoran; documentId y título válidos viajan', () => {
        const ctx = readLibraryContext(marker({
            scope: 'letters', authors: '"Buffett"', documentId: '12', documentTitle: 'Carta 2021',
        }));
        expect(ctx).toEqual({ scope: 'letters', authors: [], documentId: 12, documentTitle: 'Carta 2021' });
    });

    it('sin documentId ni título no se inventan', () => {
        const ctx = readLibraryContext(marker({ scope: 'library', authors: '["A"]' }));
        expect(ctx).toEqual({ scope: 'library', authors: ['A'] });
        expect(ctx && 'documentId' in ctx).toBe(false);
        expect(ctx && 'documentTitle' in ctx).toBe(false);
    });

    it('scope desconocido cae en library; sin marcador, null', () => {
        expect(readLibraryContext(marker({ scope: 'otra' }))?.scope).toBe('library');
        expect(readLibraryContext(null)).toBeNull();
    });

    it('ticker válido viaja en mayúsculas; ticker inválido no viaja', () => {
        expect(readLibraryContext(marker({ scope: 'library', authors: '[]', ticker: 'san.mc' }))?.ticker).toBe('SAN.MC');
        const ctx = readLibraryContext(marker({ scope: 'library', authors: '[]', ticker: '../X' }));
        expect(ctx && 'ticker' in ctx).toBe(false);
    });
});

describe('knowledgeHandoff: el handoff se valida en runtime', () => {
    it('documentId no entero o no positivo no viaja; título se acota a 240', () => {
        expect(knowledgeHandoff({ knowledge: { scope: 'letters', authors: [], documentId: -3 } })).toEqual({ scope: 'letters', authors: [] });
        expect(knowledgeHandoff({ knowledge: { scope: 'letters', authors: [], documentId: 1.5 } })).toEqual({ scope: 'letters', authors: [] });
        const ctx = knowledgeHandoff({ knowledge: { scope: 'library', authors: [], documentTitle: 'x'.repeat(300) } });
        expect(ctx?.documentTitle).toHaveLength(240);
    });

    it('scope inválido o sin knowledge devuelve null', () => {
        expect(knowledgeHandoff({ knowledge: { scope: 'otra' as 'letters', authors: [] } })).toBeNull();
        expect(knowledgeHandoff(undefined)).toBeNull();
        expect(knowledgeHandoff(null)).toBeNull();
    });

    it('ticker de biblioteca se normaliza a mayúsculas; inválido no viaja', () => {
        expect(knowledgeHandoff({ knowledge: { scope: 'library', authors: [], ticker: 'san.mc' } })).toEqual({ scope: 'library', authors: [], ticker: 'SAN.MC' });
        expect(knowledgeHandoff({ knowledge: { scope: 'library', authors: [], ticker: '../X' } })).toEqual({ scope: 'library', authors: [] });
    });
});
