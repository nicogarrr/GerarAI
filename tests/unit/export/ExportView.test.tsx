import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
const mockShowError = vi.mocked(showErrorToast);
const mockSuccess = vi.mocked(toast.success);

const YEAR = new Date().getFullYear();
const SHORT = { content: 'fecha,decision\n2026-01-01,compra POOL', contentType: 'text/csv', filename: 'diario.csv' };

async function pickOption(comboboxName: string, optionName: string) {
    fireEvent.keyDown(screen.getByRole('combobox', { name: comboboxName }), { key: 'Enter' });
    fireEvent.click(await screen.findByRole('option', { name: optionName }));
}

describe('ExportView (diario de decisiones)', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockExport.mockResolvedValue(SHORT);
    });

    it('exporta el año en curso en CSV, descarga el blob y enseña la vista previa corta', async () => {
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalled());
        expect(mockExport).toHaveBeenCalledWith(YEAR, 'csv');
        const pre = container.querySelector('pre');
        expect(pre?.textContent).toContain('fecha,decision');
        expect(pre?.textContent?.endsWith('…')).toBe(false);
        expect(mockSuccess).toHaveBeenCalledWith('Exportación completada: diario.csv');
    });

    it('la vista previa anterior desaparece al cambiar de año o formato', async () => {
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(container.querySelector('pre')).toBeInTheDocument());
        await pickOption('Año', String(YEAR - 1));
        expect(container.querySelector('pre')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(container.querySelector('pre')).toBeInTheDocument());
        await pickOption('Formato', 'JSON (datos crudos)');
        expect(container.querySelector('pre')).toBeNull();
    });

    it('una respuesta tardía descarga lo solicitado, pero no muestra su vista previa bajo otra selección', async () => {
        let finish: (value: typeof SHORT) => void = () => { throw new Error('no hay exportación pendiente'); };
        mockExport.mockImplementationOnce(() => new Promise<typeof SHORT>((resolve) => { finish = resolve; }));
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await pickOption('Año', String(YEAR - 1));
        await act(async () => finish(SHORT));
        expect(mockExport).toHaveBeenCalledExactlyOnceWith(YEAR, 'csv');
        expect(mockDownload).toHaveBeenCalledExactlyOnceWith(SHORT.filename, expect.any(Blob));
        expect(container.querySelector('pre')).toBeNull();
    });

    it('vista previa de 2000+ caracteres: se marca el corte con elipsis', async () => {
        mockExport.mockResolvedValue({ ...SHORT, content: `cabecera${'x'.repeat(2500)}cola` });
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalled());
        const pre = container.querySelector('pre');
        expect(pre?.textContent?.endsWith('…')).toBe(true);
        expect(pre?.textContent).not.toContain('cola');
    });

    it('cambiar año y formato: la acción recibe la selección', async () => {
        render(<ExportView />);
        await pickOption('Año', String(YEAR - 1));
        await pickOption('Formato', 'JSON (datos crudos)');
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockExport).toHaveBeenCalledWith(YEAR - 1, 'json'));
    });

    it('mientras exporta, el botón queda deshabilitado con el texto de progreso', async () => {
        mockExport.mockReturnValue(new Promise(() => {}));
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        const button = await screen.findByRole('button', { name: /Exportando/ });
        expect(button).toBeDisabled();
        expect(mockDownload).not.toHaveBeenCalled();
    });

    it('fallo de la acción: error por toast, sin descarga ni vista previa', async () => {
        mockExport.mockRejectedValue(new Error('down'));
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockShowError).toHaveBeenCalled());
        expect(mockDownload).not.toHaveBeenCalled();
        expect(container.querySelector('pre')).toBeNull();
    });

    it('fallo de red: el Reintentar del toast exporta con los valores actuales', async () => {
        mockExport.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue(SHORT);
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockShowError).toHaveBeenCalledTimes(1));
        await pickOption('Año', String(YEAR - 1));
        const retry = mockShowError.mock.calls[0]![1]!.onRetry as () => Promise<void>;
        await retry();
        await waitFor(() => expect(mockExport).toHaveBeenCalledTimes(2));
        expect(mockExport.mock.calls[1]).toEqual([YEAR - 1, 'csv']);
        await waitFor(() => expect(mockSuccess).toHaveBeenCalled());
    });

    it('Reintentar con una exportación en curso no duplica el envío', async () => {
        mockExport.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValue(new Promise(() => {}));
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockShowError).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockExport).toHaveBeenCalledTimes(2));
        const retry = mockShowError.mock.calls[0]![1]!.onRetry as () => Promise<void>;
        await retry();
        expect(mockExport).toHaveBeenCalledTimes(2);
    });

    it('CSV solo con cabecera (año sin datos): no se descarga ni se celebra, aviso honesto con el año', async () => {
        // Forma medida en data-engine/app/api/routes/export.py: UTF-8 con BOM y
        // siempre la cabecera de 8 columnas, aunque no haya ninguna fila.
        mockExport.mockResolvedValue({ content: '\uFEFFtype,date,ticker,value1,value2,value3,value4,value5\r\n', contentType: 'text/csv', filename: `journal-${YEAR}.csv` });
        const { container } = render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        expect(await screen.findByText(new RegExp(`Sin datos en ${YEAR}`))).toBeInTheDocument();
        expect(mockDownload).not.toHaveBeenCalled();
        expect(mockSuccess).not.toHaveBeenCalled();
        expect(container.querySelector('pre')).toBeNull();
    });

    it('JSON con las cuatro listas vacías: mismo aviso; con una fila ya descarga', async () => {
        const emptyJson = JSON.stringify({ year: YEAR, transactions: [], positions: [], plan_contributions: [], journal_entries: [], tax: null });
        mockExport.mockResolvedValueOnce({ content: emptyJson, contentType: 'application/json', filename: `journal-${YEAR}.json` });
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        expect(await screen.findByText(new RegExp(`Sin datos en ${YEAR}`))).toBeInTheDocument();
        expect(mockDownload).not.toHaveBeenCalled();
        // Una lista con contenido ya no es vacío: la descarga sigue como antes.
        const withRow = JSON.stringify({ year: YEAR, transactions: [], positions: [], plan_contributions: [], journal_entries: [{ id: 1 }], tax: null });
        mockExport.mockResolvedValueOnce({ content: withRow, contentType: 'application/json', filename: `journal-${YEAR}.json` });
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalledTimes(1));
    });

    const emptyRaw = {
        year: YEAR, exported_at: '2026-12-18', base_currency: 'EUR',
        transactions: [], positions: [], plan_contributions: [], journal_entries: [],
        personal_finance_entries: [], personal_finance_settings: null, cash_balances: [], theses: [], tax: null,
        data_lineage: { export_guard_enforced: true, blocked_fields: [], attributions: [] },
    };

    it('JSON realmente vacío con el contrato actual: no descarga metadatos solos', async () => {
        mockExport.mockResolvedValueOnce({ content: JSON.stringify(emptyRaw), contentType: 'application/json', filename: `journal-${YEAR}.json` });
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        expect(await screen.findByText(new RegExp(`Sin datos en ${YEAR}`))).toBeInTheDocument();
        expect(mockDownload).not.toHaveBeenCalled();
    });

    it.each([
        ['un ingreso de finanzas personales', { personal_finance_entries: [{ kind: 'income', amount: 123, currency: 'EUR' }] }],
        ['ajustes de finanzas personales', { personal_finance_settings: { outside_broker_balance: 0, currency: 'EUR' } }],
        ['una fila de caja', { cash_balances: [{ currency: 'USD', balance: 150 }] }],
        ['una tesis', { theses: [{ ticker: 'DEMO', version: 1 }] }],
        ['datos fiscales', { tax: { summary: {}, dividends: [{ ticker: 'DEMO' }], realized: [], misc: [] } }],
        ['un diagnóstico fiscal', { tax: { status: 'unavailable', error: 'sin datos fiscales' } }],
        ['procedencia que precisa aviso', { data_lineage: { export_guard_enforced: true, blocked_fields: [{ field: 'test' }], attributions: [] } }],
        ['una extensión desconocida', { future_records: [{ id: 1 }] }],
    ])('JSON con %s y sin entradas de diario sí se descarga', async (_label, patch) => {
        const filename = `journal-${YEAR}.json`;
        mockExport.mockResolvedValueOnce({ content: JSON.stringify({ ...emptyRaw, ...patch }), contentType: 'application/json', filename });
        render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalledExactlyOnceWith(filename, expect.any(Blob)), { timeout: 450 });
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });

    it('el aviso de año vacío desaparece al cambiar de año', async () => {
        mockExport.mockResolvedValue({ content: '\uFEFFtype,date,ticker,value1,value2,value3,value4,value5\r\n', contentType: 'text/csv', filename: `journal-${YEAR}.csv` });
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        expect(await screen.findByText(new RegExp(`Sin datos en ${YEAR}`))).toBeInTheDocument();
        await pickOption('Año', String(YEAR - 1));
        expect(screen.queryByText(new RegExp(`Sin datos en ${YEAR}`))).not.toBeInTheDocument();
    });

    it('CSV con cabecera y una fila descarga: una fila de datos no es año vacío', async () => {
        // Mata el mutante length<=2: bloquearía una descarga legítima.
        mockExport.mockResolvedValue({
            content: '\uFEFFtype,date,ticker,value1,value2,value3,value4,value5\r\njournal,2026-01-01,1,compra,nota,guardada,10,7\r\n',
            contentType: 'text/csv', filename: `journal-${YEAR}.csv`,
        });
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockDownload).toHaveBeenCalled());
        expect(mockSuccess).toHaveBeenCalledWith(`Exportación completada: journal-${YEAR}.csv`);
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });

    it.each([
        ['cuerpo vacío', ''],
        ['HTML devuelto como 2xx', '<html><body>error interno de prueba</body></html>'],
        ['objeto de error detail', '{"detail":"error interno de prueba"}'],
        ['objeto sin las listas del informe', '{}'],
        ['JSON no parseable', 'no es json'],
        ['informe de otro año', JSON.stringify({ ...emptyRaw, year: YEAR - 1 })],
        ['lista con forma incorrecta', JSON.stringify({ ...emptyRaw, positions: {} })],
        ['caja como objeto de error', JSON.stringify({ ...emptyRaw, cash_balances: { detail: 'error interno de prueba' } })],
        ['tesis como texto', JSON.stringify({ ...emptyRaw, theses: 'error interno de prueba' })],
        ['movimientos personales con forma incorrecta', JSON.stringify({ ...emptyRaw, personal_finance_entries: {} })],
        ['ajustes personales como lista', JSON.stringify({ ...emptyRaw, personal_finance_settings: [] })],
        ['Fiscalidad como texto', JSON.stringify({ ...emptyRaw, tax: 'error interno de prueba' })],
        ['procedencia con lista de avisos incorrecta', JSON.stringify({ ...emptyRaw, data_lineage: { blocked_fields: {} } })],
    ])('JSON inválido (%s): avisa del error, no descarga ni anuncia vacío', async (_label, content) => {
        const view = render(<ExportView />);
        await pickOption('Formato', 'JSON (datos crudos)');
        mockExport.mockResolvedValueOnce({ content, contentType: 'application/json', filename: `journal-${YEAR}.json` });
        const button = screen.getByRole('button', { name: 'Exportar diario' });
        fireEvent.click(button);
        await waitFor(() => expect(mockShowError).toHaveBeenCalledExactlyOnceWith(expect.any(Error), expect.any(Object)), { timeout: 450 });
        expect(mockShowError.mock.calls[0]?.[0]).not.toHaveProperty('message', expect.stringContaining('error interno de prueba'));
        expect(button).toBeEnabled();
        expect(mockDownload).not.toHaveBeenCalled();
        expect(mockSuccess).not.toHaveBeenCalled();
        expect(view.container.querySelector('pre')).toBeNull();
        expect(screen.queryByText(/Sin datos en/)).not.toBeInTheDocument();
    });

    it('una exportación con datos tras una vacía quita el aviso y celebra', async () => {
        // Sin la limpieza al reintentar, el aviso viejo convive con el toast de éxito.
        mockExport.mockResolvedValueOnce({ content: '\uFEFFtype,date,ticker,value1,value2,value3,value4,value5\r\n', contentType: 'text/csv', filename: `journal-${YEAR}.csv` });
        render(<ExportView />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        expect(await screen.findByText(new RegExp(`Sin datos en ${YEAR}`))).toBeInTheDocument();
        mockExport.mockResolvedValueOnce(SHORT);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar diario' }));
        await waitFor(() => expect(mockSuccess).toHaveBeenCalled());
        expect(screen.queryByText(new RegExp(`Sin datos en ${YEAR}`))).not.toBeInTheDocument();
    });
});
