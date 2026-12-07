import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { generateWorkProduct, showErrorToast, toastSuccess } = vi.hoisted(() => ({
    generateWorkProduct: vi.fn(),
    showErrorToast: vi.fn(),
    toastSuccess: vi.fn(),
}));
vi.mock('@/lib/actions/work-products.actions', () => ({ generateWorkProduct }));
vi.mock('@/lib/toast', () => ({ showErrorToast }));
vi.mock('sonner', () => ({ toast: { success: toastSuccess, error: vi.fn() } }));
vi.mock('@/components/ui/dialog', () => ({
    DialogContent: ({ children }: { children: React.ReactNode }) => <div role="dialog">{children}</div>,
    DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
    DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
}));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ value, onValueChange, id }: { value: string; onValueChange: (v: string) => void; id?: string }) => (
        <input id={id} aria-label="buscador" value={value} onChange={(e) => onValueChange(e.target.value)} />
    ),
}));
vi.mock('next/dynamic', () => ({
    default: () => (props: { content: string }) => <div data-testid="markdown-viewer">{props.content}</div>,
}));

import WorkProductDialog from '@/components/work-products/WorkProductDialog';
import { AppError } from '@/lib/types/errors';

const boton = () => screen.getByRole('button', { name: /Generar|Generando/ });

beforeEach(() => { vi.clearAllMocks(); });

describe('WorkProductDialog', () => {
    it('genera con el tipo por defecto, ticker recortado y años dentro de 1-20', async () => {
        generateWorkProduct.mockResolvedValue({ markdown: '# Tesis' });
        render(<WorkProductDialog />);
        fireEvent.change(screen.getByLabelText('buscador'), { target: { value: ' sap.de ' } });
        fireEvent.change(screen.getByLabelText(/Años/), { target: { value: '50' } });
        fireEvent.click(boton());
        await waitFor(() => expect(screen.getByTestId('markdown-viewer')).toHaveTextContent('# Tesis'));
        expect(generateWorkProduct).toHaveBeenCalledWith({ product_type: 'one_page_memo', ticker: 'sap.de', years: 20 });
    });

    it.each([['-5', 1], ['0', 10]])('años %s caen al suelo del rango (%s)', async (entrada, esperado) => {
        generateWorkProduct.mockResolvedValue({ markdown: '# Doc' });
        render(<WorkProductDialog />);
        fireEvent.change(screen.getByLabelText(/Años/), { target: { value: entrada } });
        fireEvent.click(boton());
        await waitFor(() => expect(generateWorkProduct).toHaveBeenCalled());
        expect(generateWorkProduct).toHaveBeenCalledWith({ product_type: 'one_page_memo', ticker: null, years: esperado });
    });

    it('al generarse con éxito se anuncia con toast.success', async () => {
        generateWorkProduct.mockResolvedValue({ markdown: '# Doc' });
        render(<WorkProductDialog />);
        fireEvent.click(boton());
        await waitFor(() => expect(screen.getByTestId('markdown-viewer')).toBeInTheDocument());
        expect(toastSuccess).toHaveBeenCalledTimes(1);
    });

    it('ticker vacío o de solo espacios viaja como null; años no numéricos caen a 10', async () => {
        generateWorkProduct.mockResolvedValue({ markdown: '# Doc' });
        render(<WorkProductDialog />);
        fireEvent.change(screen.getByLabelText('buscador'), { target: { value: '   ' } });
        fireEvent.change(screen.getByLabelText(/Años/), { target: { value: '' } });
        fireEvent.click(boton());
        await waitFor(() => expect(generateWorkProduct).toHaveBeenCalled());
        expect(generateWorkProduct).toHaveBeenCalledWith({ product_type: 'one_page_memo', ticker: null, years: 10 });
    });

    it('mientras genera: botón ocupado y deshabilitado, y el resultado anterior no se queda en pantalla', async () => {
        generateWorkProduct.mockResolvedValueOnce({ markdown: '# Viejo' });
        render(<WorkProductDialog />);
        fireEvent.click(boton());
        await waitFor(() => expect(screen.getByTestId('markdown-viewer')).toBeInTheDocument());
        let suelta!: (v: { markdown: string }) => void;
        generateWorkProduct.mockReturnValueOnce(new Promise((resolve) => { suelta = resolve; }));
        fireEvent.click(boton());
        await waitFor(() => expect(boton()).toBeDisabled());
        expect(boton()).toHaveAttribute('aria-busy', 'true');
        expect(screen.queryByTestId('markdown-viewer')).toBeNull();
        suelta({ markdown: '# Nuevo' });
        await waitFor(() => expect(screen.getByTestId('markdown-viewer')).toHaveTextContent('# Nuevo'));
        expect(boton()).not.toBeDisabled();
    });

    it('markdown vacío o de solo espacios: aviso de contenido vacío, no el visor', async () => {
        generateWorkProduct.mockResolvedValue({ markdown: '   ' });
        render(<WorkProductDialog />);
        fireEvent.click(boton());
        await waitFor(() => expect(screen.getByText(/no trajo contenido/)).toBeInTheDocument());
        expect(screen.queryByTestId('markdown-viewer')).toBeNull();
    });

    it('fallo desconocido de la acción: aviso persistente (role=alert), sin toast, sin resultado y botón libre', async () => {
        generateWorkProduct.mockRejectedValue(new Error('backend caído'));
        render(<WorkProductDialog />);
        fireEvent.click(boton());
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        // Sin acción que ofrecer (Reintentar/Recargar) no hay toast: el aviso junto al formulario basta.
        expect(showErrorToast).not.toHaveBeenCalled();
        expect(screen.queryByTestId('markdown-viewer')).toBeNull();
        expect(boton()).not.toBeDisabled();
        expect(boton()).toHaveAttribute('aria-busy', 'false');
    });

    it('fallo de red/servidor: aviso persistente Y toast con Reintentar, botón libre', async () => {
        generateWorkProduct.mockRejectedValue(new AppError('motor caído', 'EXTERNAL_API_ERROR', 502));
        render(<WorkProductDialog />);
        fireEvent.click(boton());
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        expect(showErrorToast.mock.calls[0][1]).toEqual({ onRetry: expect.any(Function) });
        expect(screen.getByRole('alert')).toBeInTheDocument();
        expect(screen.queryByTestId('markdown-viewer')).toBeNull();
        expect(boton()).not.toBeDisabled();
    });
});
