import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/export.actions', () => ({ exportJournal: vi.fn() }));
vi.mock('@/lib/download-blob', () => ({ downloadBlob: vi.fn() }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { exportJournal } from '@/lib/actions/export.actions';
import { downloadBlob } from '@/lib/download-blob';
import { showErrorToast } from '@/lib/toast';
import { toast } from 'sonner';
import ExportView from '@/components/export/ExportView';

const mockExport = vi.mocked(exportJournal);
const mockDownload = vi.mocked(downloadBlob);

const YEAR = new Date().getFullYear();

async function pickOption(comboboxName: string, optionName: string) {
    fireEvent.keyDown(screen.getByRole('combobox', { name: comboboxName }), { key: 'Enter' });
    fireEvent.click(await screen.findByRole('option', { name: optionName }));
}

describe('ExportView (lote 57): JSON que no es un objeto', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it.each(['5', 'null'])('JSON válido sin forma de informe (%s) avisa del error en vez de descargar', async (content) => {
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        mockExport.mockResolvedValueOnce({ content, contentType: 'application/json', filename: `journal-${YEAR}.json` });
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledOnce(), { timeout: 450 });
        expect(mockDownload).not.toHaveBeenCalled();
        expect(toast.success).not.toHaveBeenCalled();
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });
});
