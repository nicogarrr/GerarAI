// Pruebas de DOM del pintado markdown de las respuestas del Cerebro
// (BrainAnswerMarkdown, exportado desde GlobalBrainPanel). Mismos mocks que
// brain-panel-render.test.tsx SALVO react-markdown: aquí interesa el parser
// real con remark-gfm y los componentes de tabla/enlace.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';

import { BrainAnswerMarkdown } from '@/components/brain/GlobalBrainPanel';

// El componente carga react-markdown+remark-gfm por next/dynamic DENTRO del
// render; la primera transformación de la pila ESM de micromark tarda
// segundos. Se precalienta la caché de módulos ANTES de los tests para no
// medir ese coste como timeout del primer caso.
beforeAll(async () => {
    await Promise.all([import('react-markdown'), import('remark-gfm')]);
}, 60000);

// next/dynamic deja el esqueleto hasta que llega el chunk: cada test espera
// su propio ancla con findBy* (una sonda genérica coincide con varios nodos
// y waitFor reintenta hasta el timeout).
function renderAnswer(content: string) {
    return render(<BrainAnswerMarkdown content={content} />);
}

describe('pintado de respuestas del Cerebro', () => {
    it('una tabla GFM pinta tabla, cabecera y celdas reales', async () => {
        const { container } = renderAnswer(
            '| Ticker | P/E |\n|---|---|\n| SAN | 7,2x |\n| BBVA | 8,1x |',
        );
        const table = await screen.findByRole('table');
        expect(table.querySelectorAll('th').length).toBe(2);
        expect(table.querySelectorAll('td').length).toBe(4);
        expect(table.textContent).toContain('7,2x');
        expect(container.querySelector('div[role="region"]')).not.toBeNull();
        expect(container.querySelector('div[role="region"]')?.getAttribute('aria-label')).toBe('Tabla');
    });

    it('la tabla es desplazable por teclado y mide su ancho intrínseco', async () => {
        const { container } = renderAnswer('| A | B |\n|---|---|\n| 1.234,56 € | 7,89 % |');
        await screen.findByRole('table');
        const region = container.querySelector('div[role="region"]') as HTMLElement;
        expect(region.getAttribute('tabindex')).toBe('0');
        expect(region.className).toContain('overflow-x-auto');
        expect(region.className).toContain('max-w-full');
        expect(container.querySelector('table')?.className).toContain('w-max');
        expect(container.querySelector('td')?.className).toContain('whitespace-nowrap');
        expect(container.querySelector('td')?.className).toContain('tabular-nums');
    });

    it('los importes y porcentajes llegan intactos a las celdas', async () => {
        const { container } = renderAnswer(
            '| Métrica | Valor |\n|---|---|\n| P/E | 7,2x |\n| Rent. | +12,5 % |\n| Precio | 1.234,56 € |',
        );
        await screen.findByRole('table');
        const cells = Array.from(container.querySelectorAll('td')).map((c) => c.textContent);
        expect(cells).toContain('7,2x');
        expect(cells).toContain('+12,5 %');
        expect(cells).toContain('1.234,56 €');
    });

    it('los avisos y descargos no desaparecen del texto pintado', async () => {
        renderAnswer('Resumen.\n\nEsto no es asesoramiento financiero.');
        expect(await screen.findByText('Esto no es asesoramiento financiero.')).toBeTruthy();
    });

    it('las rutas internas de la app abren sin recargar (Link)', async () => {
        renderAnswer('[Ver análisis de ASTS](/research/ASTS)');
        const link = await screen.findByRole('link', { name: 'Ver análisis de ASTS' });
        expect(link.getAttribute('href')).toBe('/research/ASTS');
        expect(link.getAttribute('target')).toBeNull();
    });

    it('un enlace interno dentro del diálogo lo cierra al navegar', async () => {
        const close = vi.fn();
        render(<dialog open ref={(node) => { if (node) node.close = close; }}><BrainAnswerMarkdown content="[Ver ASTS](/research/ASTS)" /></dialog>);
        const link = await screen.findByRole('link', { name: 'Ver ASTS' });
        fireEvent.click(link);
        expect(close).toHaveBeenCalledTimes(1);
    });

    it('las anclas internas (#sección) abren sin recargar', async () => {
        renderAnswer('[Saltar](#resumen)');
        const link = await screen.findByRole('link', { name: 'Saltar' });
        expect(link.getAttribute('href')).toBe('#resumen');
        expect(link.getAttribute('target')).toBeNull();
    });

    it('«//host/ruta» NO es una ruta interna: abre en pestaña nueva', async () => {
        renderAnswer('[Mirror](//evil.example/x)');
        const link = await screen.findByRole('link', { name: 'Mirror' });
        expect(link.getAttribute('target')).toBe('_blank');
        expect(link.getAttribute('rel')).toContain('noopener');
    });

    it('los enlaces externos abren en pestaña nueva con rel seguro', async () => {
        renderAnswer('[Fuente SEC](https://www.sec.gov/edgar/browse/?CIK=1780312)');
        const link = await screen.findByRole('link', { name: 'Fuente SEC' });
        expect(link.getAttribute('target')).toBe('_blank');
        expect(link.getAttribute('rel')).toContain('noopener');
    });

    it('los autolinks GFM pintan URL en crudo como enlace externo', async () => {
        const { container } = renderAnswer('Detalles en www.cnmv.es y listo.');
        await screen.findByText(/Detalles/);
        const link = container.querySelector('a[href="http://www.cnmv.es"]') as HTMLAnchorElement;
        expect(link).not.toBeNull();
        expect(link.getAttribute('target')).toBe('_blank');
    });

    it('sin rehype-raw: el HTML en crudo del modelo no se interpreta', async () => {
        const { container } = renderAnswer('Texto <script>alert(1)</script> con etiqueta.');
        await screen.findByText(/con etiqueta/);
        expect(container.querySelector('script')).toBeNull();
    });

    it('una URL con & no se rompe en entidades dobles', async () => {
        renderAnswer('[Informe](https://ejemplo.es/informe?a=1&b=2)');
        const link = await screen.findByRole('link', { name: 'Informe' });
        expect(link.getAttribute('href')).toBe('https://ejemplo.es/informe?a=1&b=2');
    });

    it('markdown mal formado (tabla sin cierre) no rompe el pintado', async () => {
        const { container } = renderAnswer('| Ticker | P/E\n| SAN');
        await screen.findByText(/Ticker/);
        expect(container.querySelector('table')).toBeNull(); // sin fila separadora no hay tabla GFM
        expect(container.textContent).toContain('Ticker');
    });

    // Formato limpio (12-dic-2026): antes solo h3/ul/strong tenían estilo y
    // el resto dependía de clases `prose` muertas (sin plugin typography).
    it('titular y secciones: h1/h2/h3 con jerarquía de burbuja, sin # visibles', async () => {
        const { container } = renderAnswer('# Titular\n\n## Por qué\n\nTexto.\n\n### Riesgos\n\n- uno');
        const titular = await screen.findByRole('heading', { name: 'Titular' });
        expect(titular.tagName).toBe('H2'); // h1 del modelo se degrada: no grita en la burbuja
        expect(screen.getByRole('heading', { name: 'Por qué' }).tagName).toBe('H3');
        expect(screen.getByRole('heading', { name: 'Riesgos' }).tagName).toBe('H3');
        expect(container.textContent).not.toContain('#');
    });

    it('párrafos separados y con interlineado (antes pegados sin margen)', async () => {
        const { container } = renderAnswer('Primer párrafo con **1.234,56 €**.\n\nSegundo párrafo: +12,5 % a 12 dic 2026.');
        await screen.findByText(/Primer párrafo/);
        const ps = container.querySelectorAll('p');
        expect(ps.length).toBe(2);
        expect(ps[0].className).toContain('leading-6');
        expect(ps[0].className).toContain('my-2');
        const strong = container.querySelector('strong') as HTMLElement;
        expect(strong.textContent).toBe('1.234,56 €');
        expect(strong.className).not.toContain('bg-'); // sin pastilla mosaico
        expect(container.textContent).not.toContain('**');
    });

    it('lista numerada muestra números y la de viñetas viñetas', async () => {
        const { container } = renderAnswer('1. Primero\n2. Segundo\n\n- suelto');
        await screen.findByText('Primero');
        expect(container.querySelector('ol')?.className).toContain('list-decimal');
        expect(container.querySelector('ul')?.className).toContain('list-disc');
    });

    it('cita, código y separador tienen estilo propio y no desbordan', async () => {
        const { container } = renderAnswer('> Cita literal\n\nUsa `PER` así:\n\n```\ncodigo_muy_largo_sin_espacios_que_debe_desplazarse\n```\n\n---\n\nFin.');
        await screen.findByText(/Cita literal/);
        expect(container.querySelector('blockquote')?.className).toContain('border-l-2');
        expect(container.querySelector('pre')?.className).toContain('overflow-x-auto');
        expect(container.querySelector('hr')).not.toBeNull();
        expect(container.textContent).not.toContain('```');
    });

    it('permite enfocar y desplazar un bloque de código largo con teclado', async () => {
        const { container } = renderAnswer('```python\n' + 'x'.repeat(200) + '\n```');
        await screen.findByText('x'.repeat(200));
        const code = container.querySelector('pre');
        expect(code?.tabIndex).toBe(0);
        code?.focus();
        expect(document.activeElement).toBe(code);
    });

    it('una lista de tareas no añade otra viñeta al estado de la casilla', async () => {
        renderAnswer('- [x] Revisar fuente\n- [ ] Validar margen\n- Otra nota');
        const done = await screen.findByRole('checkbox', { checked: true });
        const pending = screen.getByRole('checkbox', { checked: false });
        expect((done as HTMLInputElement).disabled).toBe(true);
        expect((pending as HTMLInputElement).disabled).toBe(true);
        expect(done.closest('li')?.classList.contains('list-none')).toBe(true);
        expect(pending.closest('li')?.classList.contains('list-none')).toBe(true);
        expect(screen.getByText('Otra nota').closest('li')?.classList.contains('list-none')).toBe(false);
    });

    it('respuesta completa de producto: qué/por qué/riesgos/invalidación legibles', async () => {
        const { container } = renderAnswer(
            '**Respuesta directa:** la posición pesa un 18,4 % de la cartera a 12 dic 2026.\n\n### Por qué\n- Subió un 12,5 % en el trimestre.\n- El resto bajó.\n\n### Riesgos\n- Concentración: una sola empresa.\n\n### Qué lo invalidaría\n- Que el peso supere el 25,0 %.',
        );
        await screen.findByText(/Respuesta directa/);
        expect(screen.getByRole('heading', { name: 'Por qué' })).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Qué lo invalidaría' })).toBeTruthy();
        expect(container.textContent).toContain('18,4 %');
        expect(container.textContent).not.toContain('###');
        expect(container.textContent).not.toContain('**');
    });
});
