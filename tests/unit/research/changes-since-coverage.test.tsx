import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChangesSinceVisit } from '@/components/research/ChangesSinceVisit';

// Cobertura de ramas del banner «desde tu última visita» (puerta >=85% por
// archivo): métricas con/sin anterior y fuente, total cero, sin referencia y
// «marcar como leído».
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
const payload = (over: Record<string, unknown> = {}) => ({
    since: '2026-10-01T10:00:00Z',
    documentos: { total: 1, items: [{ titulo: 'Doc sin enlace', tipo: 'filing', url: null, fecha: null }] },
    hechos: { total: 1, por_metrica: [{ metric: 'market_cap', n: 1 }] },
    cambios_metricas: [
        { metric: 'market_cap', unidad: 'USD', anterior: { valor: 1000000, periodo: 'FY2024' }, nuevo: { valor: 2500000, periodo: 'FY2025' }, fuente: 'SEC' },
        { metric: 'revenue', anterior: null, nuevo: { valor: 42, periodo: 'FY2025' }, fuente: null },
    ],
    cambios_tesis: [{ resumen: 'Cambio X.', direccion: 'neg', requiere_revision: false, fecha: '2026-10-02' }],
    ...over,
});

afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); window.sessionStorage.clear(); });

describe('ChangesSinceVisit cobertura de ramas', () => {
    it('pinta cambios de métricas con anterior tachado, sin fuente y doc sin URL', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json(payload())));
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-10-01T10:00:00.000Z');
        render(<ChangesSinceVisit ticker="AAPL" />);
        await screen.findByRole('region');
        expect(screen.getByRole('list', { name: 'Qué ha cambiado' })).toBeInTheDocument();
        // anterior presente => valor tachado; ausente => sin <s>.
        expect(screen.getAllByText(/M( |\u00a0)USD/).length).toBeGreaterThan(0);
        expect(screen.getByText(/dato nuevo \(FY2025\)/)).toBeInTheDocument();
        expect(screen.getByText(/Fuente: SEC/)).toBeInTheDocument();
        // Documento sin URL: texto plano, sin enlace.
        expect(screen.getByText('Doc sin enlace')).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Doc sin enlace' })).toBeNull();
    });

    it('«marcar como leído» limpia el banner', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json(payload())));
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-10-01T10:00:00.000Z');
        const { container } = render(<ChangesSinceVisit ticker="AAPL" />);
        await screen.findByRole('region');
        fireEvent.click(screen.getByRole('button', { name: 'Marcar como leído' }));
        expect(container.firstChild).toBeNull();
    });

    it('sin cambios (total 0) no pinta nada', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json(payload({
            documentos: { total: 0, items: [] },
            hechos: { total: 0, por_metrica: [] },
            cambios_metricas: [],
            cambios_tesis: [],
        }))));
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-10-01T10:00:00.000Z');
        const { container } = render(<ChangesSinceVisit ticker="AAPL" />);
        await vi.waitFor(() => expect(screen.queryByRole('region')).toBeNull());
        expect(container.firstChild).toBeNull();
    });

    it('sin referencia guardada no llama a la API', async () => {
        const spy = vi.fn().mockResolvedValue(json(payload()));
        vi.stubGlobal('fetch', spy);
        const { container } = render(<ChangesSinceVisit ticker="AAPL" />);
        await new Promise((r) => setTimeout(r, 20));
        expect(spy).not.toHaveBeenCalled();
        expect(container.firstChild).toBeNull();
    });

    it('fallo de red deja el banner vacío', async () => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValueOnce(new Error('down')));
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-10-01T10:00:00.000Z');
        const { container } = render(<ChangesSinceVisit ticker="AAPL" />);
        await new Promise((r) => setTimeout(r, 20));
        expect(container.firstChild).toBeNull();
    });
});
