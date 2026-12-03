import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BrainGuideAnswer } from '@/components/brain/BrainGuideAnswer';
import type { AssistantResponse } from '@/lib/research/assistant-contract';

const response = (overrides: Partial<AssistantResponse> = {}): AssistantResponse => ({
    mode: 'guide', status: 'answered', answer: 'Respuesta de prueba sin cifras.',
    sections: [{ key: 'facts', body: 'Hecho de prueba.', citation_ids: ['filing'] }],
    citations: [{ id: 'filing', kind: 'document_chunk', source: 'Informe de prueba', url: 'https://example.org/report', as_of: null, excerpt: null }],
    missing_data: [], suggested_next_steps: [], review_id: null, writeback: false,
    ...overrides,
});

describe('BrainGuideAnswer: aristas que la respuesta feliz no toca', () => {
    it('modo exploración: la cabecera nombra exploración, no empresa', () => {
        render(<BrainGuideAnswer result={response({ mode: 'exploration' as never })} />);
        expect(screen.getByText(/exploración/)).toBeTruthy();
    });

    it('tipo de cita desconocido se declara sin clasificar, no se inventa etiqueta', () => {
        const r = response();
        r.citations[0].kind = 'algo_nuevo' as never;
        render(<BrainGuideAnswer result={r} />);
        expect(screen.getByText('Fuente sin clasificar')).toBeTruthy();
    });

    it('fuente sin nombre en la bibliografía: con enlace y sin enlace se declara, nunca un hueco', () => {
        // citation_ids vacío en secciones: el único "Fuente sin nombre" posible es el de la bibliografía.
        const withUrl = response({ sections: [{ key: 'facts', body: 'Hecho.', citation_ids: [] }] });
        withUrl.citations[0].source = '';
        const first = render(<BrainGuideAnswer result={withUrl} />);
        expect(screen.getAllByText('Fuente sin nombre')).toHaveLength(1);
        first.unmount();
        const noUrl = response({ sections: [{ key: 'facts', body: 'Hecho.', citation_ids: [] }] });
        noUrl.citations[0].source = '';
        noUrl.citations[0].url = null;
        render(<BrainGuideAnswer result={noUrl} />);
        expect(screen.getAllByText('Fuente sin nombre')).toHaveLength(1);
    });

    it('fuente sin nombre referenciada desde una sección: la referencia también la declara', () => {
        const r = response();
        r.citations[0].source = '';
        render(<BrainGuideAnswer result={r} />);
        expect(screen.getAllByText(/Fuente sin nombre/).length).toBeGreaterThan(1);
    });

    it('extracto original disponible: expandible nativo con el texto', () => {
        const r = response();
        r.citations[0].excerpt = 'Párrafo literal del documento.';
        render(<BrainGuideAnswer result={r} />);
        expect(screen.getByText('Extracto original')).toBeTruthy();
        expect(screen.getByText('Párrafo literal del documento.')).toBeTruthy();
    });

    it('la conclusión de una respuesta contestada llega abierta; otra sección, cerrada', () => {
        render(<BrainGuideAnswer result={response({ sections: [
            { key: 'conclusion', body: 'Conclusión de prueba.', citation_ids: [] },
            { key: 'facts', body: 'Hecho de prueba.', citation_ids: [] },
        ] })} />);
        const details = [...document.querySelectorAll('details')];
        expect(details[0].hasAttribute('open')).toBe(true);
        expect(details[1].hasAttribute('open')).toBe(false);
    });

    it('la conclusión de una respuesta NO contestada llega cerrada: no se simula una conclusión que no hay', () => {
        render(<BrainGuideAnswer result={response({ status: 'insufficient_data', sections: [
            { key: 'conclusion', body: 'No hay datos suficientes.', citation_ids: [] },
        ] })} />);
        const details = [...document.querySelectorAll('details')];
        expect(details[0].hasAttribute('open')).toBe(false);
    });

    it('sección con clave desconocida se declara sin clasificar', () => {
        render(<BrainGuideAnswer result={response({ sections: [{ key: 'nueva_clave' as never, body: 'Texto.', citation_ids: [] }] })} />);
        expect(screen.getByText('Sección sin clasificar')).toBeTruthy();
    });

    it('referencia de sección a fuente sin nombre también se declara', () => {
        const r = response();
        r.citations[0].source = '';
        render(<BrainGuideAnswer result={r} />);
        expect(screen.getAllByText(/Fuente sin nombre/).length).toBeGreaterThan(0);
    });

    it('con datos ausentes enumerados salen en lista, no el texto de "no indicado"', () => {
        render(<BrainGuideAnswer result={response({ missing_data: ['Precio de la prima al 2026-11-30'] })} />);
        expect(screen.getByText('Precio de la prima al 2026-11-30')).toBeTruthy();
        expect(screen.queryByText(/no ha indicado qué información falta/)).toBeNull();
    });

    it('próximos pasos sugeridos se pintan cuando llegan', () => {
        render(<BrainGuideAnswer result={response({ suggested_next_steps: ['Comprobar la fecha de la próxima presentación'] })} />);
        expect(screen.getByText('Próximos pasos sugeridos')).toBeTruthy();
        expect(screen.getByText('Comprobar la fecha de la próxima presentación')).toBeTruthy();
    });

    it('sección vacía con respuesta contestada: copy de sección vacía, no el de datos insuficientes', () => {
        render(<BrainGuideAnswer result={response({ sections: [{ key: 'facts', body: '  ', citation_ids: [] }] })} />);
        expect(screen.getByText(/Sección sin cuerpo: el asistente la ha enviado vacía/)).toBeTruthy();
        expect(screen.queryByText(/Datos insuficientes/)).toBeNull();
    });
});
