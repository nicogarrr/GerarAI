import { fireEvent, render, screen, within } from '@testing-library/react';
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

describe('BrainGuideAnswer: fuentes comprobables y mensajes sin motivos inventados', () => {
    it('enlaza cada sección con la fuente concreta, no solo con un contador', () => {
        render(<BrainGuideAnswer result={response()} />);
        const references = screen.getByRole('list', { name: 'Fuentes de esta sección' });
        const reference = within(references).getByRole('link', { name: 'Fuente 1: Informe de prueba' });
        const target = document.getElementById(reference.getAttribute('href')!.slice(1));
        expect(target).toHaveTextContent('Informe de prueba');
        expect(within(target!).getByRole('link')).toHaveAttribute('href', 'https://example.org/report');
    });
    it('conserva el orden del catálogo y no duplica citas en la misma sección', () => {
        render(<BrainGuideAnswer result={response({ sections: [{ key: 'facts', body: 'Texto', citation_ids: ['filing', 'filing'] }] })} />);
        expect(within(screen.getByRole('list', { name: 'Fuentes de esta sección' })).getAllByRole('link')).toHaveLength(1);
    });
    it('avisa si la referencia apunta a una fuente ausente sin fabricar un enlace', () => {
        render(<BrainGuideAnswer result={response({ citations: [] })} />);
        expect(screen.getByText(/Referencia sin fuente disponible/)).toBeInTheDocument();
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(screen.getByText(/El asistente no ha adjuntado fuentes/)).toBeInTheDocument();
    });
    it('no presenta como citada una sección que no tiene referencias', async () => {
        render(<BrainGuideAnswer result={response({ sections: [{ key: 'hypotheses', body: 'Hipótesis de prueba.', citation_ids: [] }] })} />);
        // El aviso por sección se quitó a propósito (el bloque de fuentes del
        // final lo dice una vez). Se afirma en POSITIVO que la sección existe
        // y muestra su texto, y que abierta no atribuye fuentes que no tiene:
        // sin esto las negativas pasarían aunque la sección desapareciera.
        const summary = screen.getByText('Hipótesis', { selector: 'summary' });
        const section = summary.closest('details') as HTMLDetailsElement;
        expect(section).not.toBeNull();
        fireEvent.click(summary);
        section.open = true;
        expect(await within(section).findByText('Hipótesis de prueba.')).toBeVisible();
        expect(within(section).queryByRole('list', { name: 'Fuentes de esta sección' })).not.toBeInTheDocument();
        expect(within(section).queryByRole('link')).not.toBeInTheDocument();
        expect(within(section).queryByText(/Referencia sin fuente disponible/)).not.toBeInTheDocument();
        expect(within(section).queryByText(/Sin citas para esta sección/)).not.toBeInTheDocument();
    });
    it('no deduce por qué una sección llegó vacía ni promete una lista inexistente', () => {
        render(<BrainGuideAnswer result={response({ status: 'insufficient_data', answer: '  ', sections: [{ key: 'facts', body: '', citation_ids: [] }] })} />);
        expect(screen.getByText(/no indica el motivo de este apartado vacío/)).toBeInTheDocument();
        expect(screen.getByText(/no ha indicado qué información falta/)).toBeInTheDocument();
        expect(screen.queryByText(/porque la evidencia no daba/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Lo que falta está enumerado/)).not.toBeInTheDocument();
    });
    it('una respuesta vacía no afirma que existan secciones o citas cuando no existen', () => {
        render(<BrainGuideAnswer result={response({ answer: '', sections: [], citations: [] })} />);
        expect(screen.getByText(/El asistente ha devuelto la respuesta sin texto/)).toBeInTheDocument();
        expect(screen.queryByText(/Lo que sí ha enviado/)).not.toBeInTheDocument();
    });
    it('mantiene las URLs inseguras como texto sin convertirlas en enlaces externos', () => {
        const fixture = response();
        fixture.citations[0].url = 'javascript:alert(1)';
        render(<BrainGuideAnswer result={fixture} />);
        expect(screen.queryByRole('link', { name: /^Informe de prueba/ })).not.toBeInTheDocument();
    });
    it('dos respuestas no comparten el destino de sus referencias', () => {
        const { container } = render(<><BrainGuideAnswer result={response()} /><BrainGuideAnswer result={response()} /></>);
        const links = screen.getAllByRole('link', { name: 'Fuente 1: Informe de prueba' });
        expect(links[0].getAttribute('href')).not.toBe(links[1].getAttribute('href'));
        const ids = [...container.querySelectorAll('[id]')].map((item) => item.id);
        expect(new Set(ids).size).toBe(ids.length);
    });
});

describe('BrainGuideAnswer: saltos locales dentro del diálogo', () => {
    it('mantiene la URL de la tesis y devuelve el foco a la referencia de origen', async () => {
        const previous = window.location.href;
        window.history.replaceState(null, '', '/research/POOL?view=thesis#thesis-history-94');
        try {
            const original = window.location.href;
            const data = response();
            data.citations[0].excerpt = 'Revenue declined by 8%.';
            render(<dialog open><BrainGuideAnswer result={data} /></dialog>);
            const section = screen.getByText('Hechos').closest('details')!;
            section.open = true;
            const ref = within(section).getByRole('link');
            ref.focus();
            fireEvent.click(ref);
            await new Promise(resolve => setTimeout(resolve, 10));
            expect(window.location.href).toBe(original);
            const target = document.getElementById((ref as HTMLAnchorElement).hash.slice(1))!;
            expect(target).toHaveFocus();
            expect(within(target).getByText(data.citations[0].excerpt)).toBeVisible();
            section.open = false;
            fireEvent.click(within(target).getByRole('button', { name: /Volver.*Hechos/ }));
            expect(section.open).toBe(true);
            expect(ref).toHaveFocus();
            expect(window.location.href).toBe(original);
        } finally {
            window.history.replaceState(null, '', previous);
        }
    });
    it('si dos secciones del contrato comparten cita, vuelve a la última, incluso con dos respuestas', () => {
        const data = response({ sections: [
            { key: 'facts', body: 'Detalle', citation_ids: ['filing'] },
            { key: 'contradictions', body: 'Contraste', citation_ids: ['filing'] },
        ] });
        render(<dialog open><BrainGuideAnswer result={data} /><BrainGuideAnswer result={data} /></dialog>);
        const facts = screen.getAllByText('Hechos')[1].closest('details')!;
        const contrast = screen.getAllByText('Contradicciones')[1].closest('details')!;
        facts.open = contrast.open = true;
        fireEvent.click(within(facts).getByRole('link'));
        const ref = within(contrast).getByRole('link');
        fireEvent.click(ref);
        const back = screen.getByRole('button', { name: /Volver.*Contradicciones/ });
        expect(document.getElementById((ref as HTMLAnchorElement).hash.slice(1))).toContainElement(back);
        fireEvent.click(back);
        expect(ref).toHaveFocus();
        expect(screen.queryByRole('button', { name: /Volver/ })).toBeNull();
    });
});
