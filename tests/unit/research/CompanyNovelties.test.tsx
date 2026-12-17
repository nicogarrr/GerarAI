import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CompanyNovelties } from '@/components/research/CompanyNovelties';

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); });

const item = (over: Record<string, unknown> = {}) => ({
    id: 1, titulo: 'Titular uno', fecha: '2026-12-04T12:00:00+00:00', evidencia: 'confirmado',
    fuente: 'SEC', fuente_regulatoria: true, url: 'https://www.sec.gov/Archives/a', n_publicadores: 1, ...over,
});

describe('CompanyNovelties', () => {
    let fetchMock: ReturnType<typeof vi.fn>;
    beforeEach(() => { fetchMock = vi.fn(); vi.stubGlobal('fetch', fetchMock); });

    it('pide 14 dias con el ticker codificado y pinta lista sin numerar con nivel de evidencia', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 3, items: [
            item(),
            item({ id: 2, titulo: 'Titular dos', evidencia: 'reportado', fuente: 'Reuters', url: 'https://reuters.com/b', n_publicadores: 2 }),
            item({ id: 3, titulo: 'Titular tres', evidencia: 'solo_reportado', fuente: 'blog', url: null }),
        ] }));
        render(<CompanyNovelties ticker="BRK/B" />);
        // Mientras carga hay esqueleto con titulo, no un hueco que aparece de golpe.
        expect(screen.getByTestId('company-novelties-skeleton')).toBeTruthy();
        await screen.findByText('Titular uno');
        expect(screen.queryByTestId('company-novelties-skeleton')).toBeNull();
        // El criterio de orden se declara: seleccion por evidencia, fecha descendente.
        expect(screen.getByText(/Se seleccionan las historias con mejor evidencia y se muestran de más reciente a más antigua/)).toBeTruthy();
        expect(fetchMock.mock.calls[0][0]).toBe('/api/companies/BRK%2FB/novedades?days=14');
        expect(screen.getAllByRole('listitem')).toHaveLength(3);
        const tags = Array.from(document.querySelectorAll('[data-evidence]')).map((n) => [n.getAttribute('data-evidence'), n.textContent]);
        expect(tags).toEqual([
            ['confirmado', 'fuente regulatoria'],
            ['reportado', 'reportado (2 o más identificadores de medio)'],
            ['solo_reportado', 'reportado (1 identificador de medio)'],
        ]);
        expect(screen.getAllByRole('link').filter(link => link.getAttribute('target') === '_blank')).toHaveLength(2);
        expect(screen.getByRole('link', { name: 'Ver el archivo de noticias' })).toHaveAttribute('href', '/research/BRK%2FB?view=fuentes#noticias');
        expect(screen.getAllByRole('listitem')[1].textContent).toContain('Titular dos reportado');
        expect(screen.getByText(/sin enlace de fuente disponible/)).toBeTruthy();
    });

    it('does not claim verification or a publisher count without evidence', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 3, items: [
            item({ id: 3, titulo: 'Etiqueta histórica', fuente_regulatoria: undefined }),
            item({ evidencia: 'solo_reportado', n_publicadores: 0, url: null }),
            item({ id: 2, evidencia: 'reportado', n_publicadores: 1, url: null }),
        ] }));
        render(<CompanyNovelties ticker="AST" />);
        expect(await screen.findAllByText('fuente no determinada')).toHaveLength(3);
        expect(screen.getByText(/las copias pueden contar varias veces/i)).toHaveTextContent('la etiqueta no verifica el titular');
    });

    it('solo enlaza https y con rel seguro', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 2, items: [
            item({ url: 'http://x.com/a' }), item({ id: 2, titulo: 'js', url: 'javascript:alert(1)' }),
        ] }));
        render(<CompanyNovelties ticker="AST" />);
        await screen.findByText('Titular uno');
        expect(screen.queryAllByRole('link').filter(link => link.getAttribute('target') === '_blank')).toHaveLength(0);
        expect(screen.getAllByText(/sin enlace de fuente disponible/)).toHaveLength(2);
    });

    it('enlace https lleva noopener noreferrer', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 1, items: [item()] }));
        render(<CompanyNovelties ticker="AST" />);
        const link = await screen.findByRole('link', { name: 'Abrir fuente' });
        expect(link.getAttribute('rel')).toBe('noopener noreferrer');
        expect(link.getAttribute('target')).toBe('_blank');
    });

    it('sin items: N/D con motivo y sin lista', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 0, items: [], motivo_nd: 'sin_noticias_guardadas_en_la_ventana' }));
        render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/N\/D: no hay novedades verificadas de esta empresa en los últimos 14 días/);
        expect(screen.queryByRole('list')).toBeNull();
    });

    it('error de red o respuesta no valida: aviso de no disponible, nunca "sin novedades"', async () => {
        fetchMock.mockRejectedValueOnce(new Error('x'));
        const { unmount } = render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/Novedades no disponibles ahora/);
        expect(screen.queryByText(/N\/D: no hay novedades verificadas/)).toBeNull();
        unmount();
        fetchMock.mockResolvedValueOnce(json({ status: 'unavailable' }, 502));
        render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/Novedades no disponibles ahora/);
        unmount();
        fetchMock.mockResolvedValueOnce(json({ foo: 1 }));
        render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/Novedades no disponibles ahora/);
    });

    it('muestra cuantas historias mas hay y el aviso de lectura parcial solo cuando toca', async () => {
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 14, items: [item()], parcial: true }));
        const { unmount } = render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/Hay 13 historias más/);
        expect(screen.getByText(/Lectura parcial/)).toBeTruthy();
        unmount();
        fetchMock.mockResolvedValueOnce(json({ dias: 14, total_historias: 1, items: [item()], parcial: false }));
        render(<CompanyNovelties ticker="AST" />);
        await waitFor(() => expect(screen.getByText('Titular uno')).toBeTruthy());
        expect(screen.queryByText(/Hay \d+ historias más/)).toBeNull();
        expect(screen.queryByText(/Lectura parcial/)).toBeNull();
    });

    it.each([
        ['sin items', { foo: 1 }],
        ['items no es lista', { items: 'x', dias: 14 }],
        ['dias no es numero', { items: [], dias: '14' }],
        ['null', null],
    ])('payload invalido (%s): no disponible', async (_name, body) => {
        fetchMock.mockResolvedValueOnce(json(body));
        render(<CompanyNovelties ticker="AST" />);
        await screen.findByText(/Novedades no disponibles ahora/);
        expect(screen.queryByText(/N\/D: no hay novedades verificadas/)).toBeNull();
    });
});
