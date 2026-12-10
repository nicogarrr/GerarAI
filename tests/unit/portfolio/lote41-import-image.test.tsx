import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';

const m = vi.hoisted(() => ({
    refresh: vi.fn(),
    success: vi.fn(),
    preview: vi.fn(async () => ({ ok: true, data: { image_hash: 'a'.repeat(64), rows: [{ raw: 'ASTS 12 USD', identity: 'ASTS', quantity: '12', currency: 'USD', warning: 'Revisa' }], message: 'Revisa las filas' } })),
    search: vi.fn(async () => ({ ok: true, data: [{ ticker: 'ASTS', name: 'AST SpaceMobile', exchange: 'NASDAQ', currency: 'USD' }] })),
    review: vi.fn(async () => ({ ok: true, data: { review_id: 1, can_confirm: true, base_currency: 'EUR', already_imported: false, rows: [] } })),
    confirm: vi.fn(async () => ({ ok: true, data: { status: 'imported', positions_imported: 1 } })),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh }) }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: vi.fn() } }));
vi.mock('@/lib/actions/portfolio-image.actions', () => ({
    previewPortfolioImage: m.preview,
    searchImageInstrument: m.search,
    reviewPortfolioImage: m.review,
    confirmPortfolioImage: m.confirm,
}));

import ImportImageButton from '@/components/portfolio/ImportImageButton';

beforeEach(() => {
    vi.clearAllMocks();
    m.preview.mockImplementation(async () => ({ ok: true, data: { image_hash: 'a'.repeat(64), rows: [{ raw: 'ASTS 12 USD', identity: 'ASTS', quantity: '12', currency: 'USD', warning: 'Revisa' }], message: 'Revisa las filas' } }));
    m.search.mockImplementation(async () => ({ ok: true, data: [{ ticker: 'ASTS', name: 'AST SpaceMobile', exchange: 'NASDAQ', currency: 'USD' }] }));
    m.review.mockImplementation(async () => ({ ok: true, data: { review_id: 1, can_confirm: true, base_currency: 'EUR', already_imported: false, rows: [] } }));
    m.confirm.mockImplementation(async () => ({ ok: true, data: { status: 'imported', positions_imported: 1 } }));
});
afterEach(cleanup);

async function openWithImage() {
    render(<ImportImageButton />);
    fireEvent.click(screen.getByRole('button', { name: 'Importar captura' }));
    fireEvent.change(screen.getByLabelText('Elegir captura'), { target: { files: [new File(['png'], 'test.png', { type: 'image/png' })] } });
    await screen.findByText('Leído: ASTS 12 USD');
}

const TWO_ROWS = [
    { raw: 'ASTS 12 USD', identity: 'ASTS', quantity: '12', currency: 'USD', warning: 'Revisa' },
    { raw: 'NVDA 5 USD', identity: 'NVDA', quantity: '5', currency: 'USD', warning: 'Revisa' },
];

describe('ImportImageButton (lote 41)', () => {
    it('un tipo de imagen no soportado se rechaza en linea sin llamar al preview', async () => {
        render(<ImportImageButton />);
        fireEvent.click(screen.getByRole('button', { name: 'Importar captura' }));
        fireEvent.change(screen.getByLabelText('Elegir captura'), { target: { files: [new File(['x'], 'test.gif', { type: 'image/gif' })] } });
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(m.preview).not.toHaveBeenCalled();
    });

    it('un fallo del preview se ve en linea', async () => {
        m.preview.mockRejectedValue(new Error('motor caido'));
        render(<ImportImageButton />);
        fireEvent.click(screen.getByRole('button', { name: 'Importar captura' }));
        fireEvent.change(screen.getByLabelText('Elegir captura'), { target: { files: [new File(['png'], 'test.png', { type: 'image/png' })] } });
        const alert = await screen.findByRole('alert');
        expect(alert.textContent).toContain('motor caido');
    });

    it('busqueda sin resultados lo dice en la fila', async () => {
        m.search.mockImplementation(async () => ({ ok: true, data: [] }));
        await openWithImage();
        fireEvent.click(screen.getByRole('button', { name: 'Buscar instrumento' }));
        await waitFor(() => expect(m.search).toHaveBeenCalled());
        expect(await screen.findByText(/Sin coincidencias/)).toBeTruthy();
    });

    it('descartar una fila la quita de la lista', async () => {
        await openWithImage();
        expect(screen.getByText('ASTS 12 USD', { exact: false })).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: /descartar|saltar|omitir/i }));
        await waitFor(() => expect(screen.queryByText('Leído: ASTS 12 USD')).toBeNull());
    });

    it('cantidad invalida se marca y se explica; valida confirma el formato', async () => {
        await openWithImage();
        const qty = screen.getByPlaceholderText(/sin miles/);
        fireEvent.change(qty, { target: { value: '1.2.3' } });
        expect(await screen.findByText(/Cantidad no válida/)).toBeTruthy();
        expect(qty).toHaveAttribute('aria-invalid', 'true');
        fireEvent.change(qty, { target: { value: '12,5' } });
        expect(await screen.findByText('Se guardará como 12,5 acciones.')).toBeTruthy();
    });

    it('sin cotizaciones (can_confirm false) avisa y el confirmar queda deshabilitado', async () => {
        m.review.mockImplementation(async () => ({ ok: true, data: { review_id: 1, can_confirm: false, base_currency: 'EUR', already_imported: false, rows: [] } }));
        await openWithImage();
        fireEvent.click(screen.getByRole('button', { name: 'Buscar instrumento' }));
        fireEvent.click(await screen.findByRole('button', { name: /ASTS · AST SpaceMobile/ }));
        fireEvent.click(screen.getByRole('checkbox'));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Consultar precios y revisar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Consultar precios y revisar' }));
        await waitFor(() => expect(m.review).toHaveBeenCalled());
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(screen.getByRole('button', { name: 'Confirmar y guardar posiciones' })).toBeDisabled();
    });

    it('«Corregir filas» vuelve a la edicion sin perder las filas', async () => {
        await openWithImage();
        fireEvent.click(screen.getByRole('button', { name: 'Buscar instrumento' }));
        fireEvent.click(await screen.findByRole('button', { name: /ASTS · AST SpaceMobile/ }));
        fireEvent.click(screen.getByRole('checkbox'));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Consultar precios y revisar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Consultar precios y revisar' }));
        fireEvent.click(await screen.findByRole('button', { name: /corregir/i }));
        expect(screen.getByText('Leído: ASTS 12 USD')).toBeTruthy();
    });

    it('confirmar una captura ya importada avisa de que ya estaba guardada', async () => {
        m.confirm.mockImplementation(async () => ({ ok: true, data: { status: 'already_imported', positions_imported: 0 } }));
        await openWithImage();
        fireEvent.click(screen.getByRole('button', { name: 'Buscar instrumento' }));
        fireEvent.click(await screen.findByRole('button', { name: /ASTS · AST SpaceMobile/ }));
        fireEvent.click(screen.getByRole('checkbox'));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Consultar precios y revisar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Consultar precios y revisar' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Confirmar y guardar posiciones' }));
        await waitFor(() => expect(m.confirm).toHaveBeenCalledWith(1));
        expect(m.success).toHaveBeenCalled();
        expect(m.refresh).toHaveBeenCalled();
    });

    it('descartar una fila de varias deja las demas intactas (pin del filtro i !== index)', async () => {
        m.preview.mockImplementation(async () => ({ ok: true, data: { image_hash: 'a'.repeat(64), rows: TWO_ROWS, message: 'Revisa las filas' } }));
        await openWithImage();
        await screen.findByText('Leído: ASTS 12 USD');
        await screen.findByText('Leído: NVDA 5 USD');
        fireEvent.click(screen.getAllByRole('button', { name: /descartar|saltar|omitir/i })[1]);
        await waitFor(() => expect(screen.queryByText('Leído: NVDA 5 USD')).toBeNull());
        // El borrador superviviente es ASTS: pineamos su valor, no solo el texto crudo
        // (con el mutante i === index quedaria NVDA mostrando el raw de ASTS).
        expect(screen.getByLabelText('Instrumento')).toHaveValue('ASTS');
        expect(screen.getAllByRole('button', { name: /descartar|saltar|omitir/i })).toHaveLength(1);
    });

    it('el toast de ya-importada lleva el mensaje propio, no el de recuento (pin del ternario alreadySaved)', async () => {
        m.confirm.mockImplementation(async () => ({ ok: true, data: { status: 'already_imported', positions_imported: 0 } }));
        await openWithImage();
        fireEvent.click(screen.getByRole('button', { name: 'Buscar instrumento' }));
        fireEvent.click(await screen.findByRole('button', { name: /ASTS · AST SpaceMobile/ }));
        fireEvent.click(screen.getByRole('checkbox'));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Consultar precios y revisar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Consultar precios y revisar' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Confirmar y guardar posiciones' }));
        await waitFor(() => expect(m.success).toHaveBeenCalled());
        expect(m.success).toHaveBeenCalledWith('Esta importación ya estaba guardada');
    });
});
