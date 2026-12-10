import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/export.actions', () => ({ exportJournal: vi.fn() }));
vi.mock('@/lib/download-blob', () => ({ downloadBlob: vi.fn() }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { exportJournal } from '@/lib/actions/export.actions';
import { downloadBlob } from '@/lib/download-blob';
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

    it('un JSON que parsea a escalar (número) NO es vacío: la descarga sigue', async () => {
        // Mata la guarda `typeof data !== 'object' || data === null`: parsea
        // bien pero no es un objeto exportable; la cota declarada es nunca
        // bloquear una descarga legítima en una forma no prevista.
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        mockExport.mockResolvedValueOnce({ content: '5', contentType: 'application/json', filename: `journal-${YEAR}.json` });
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalledTimes(1));
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });

    it('un JSON null literal tampoco bloquea la descarga', async () => {
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        mockExport.mockResolvedValueOnce({ content: 'null', contentType: 'application/json', filename: `journal-${YEAR}.json` });
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalledTimes(1));
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });
});
