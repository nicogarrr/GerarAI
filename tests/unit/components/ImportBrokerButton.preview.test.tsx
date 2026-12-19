import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }) }));
vi.mock('@/lib/actions/broker-import.actions', () => ({ previewBrokerImport: vi.fn(), previewPortableImport: vi.fn(), commitBrokerImport: vi.fn() }));
import ImportBrokerButton from '@/components/portfolio/ImportBrokerButton';
import { previewBrokerImport, commitBrokerImport } from '@/lib/actions/broker-import.actions';
import { LocaleProvider } from '@/lib/i18n/client';
const rows = [{ row_number: 1, ticker: 'OLD', date: '2026-12-01', action: 'buy', quantity: 10, price: 20, fees: 0, currency: 'EUR' }];
const prior = { success: true, total_rows: 1, valid_rows_count: 1, invalid_rows_count: 0, detected_columns: {}, preview_items: rows, warnings: [], errors: [] };
afterEach(() => window.history.replaceState(null, '', '/'));

describe('importador: la confirmación pertenece al último fichero leído', () => {
    it.each([
        ['es', 'Importar 1 operaciones', 'Cambiar fichero', 'Elegir extracto'],
        ['en', 'Import 1 trades', 'Change file', 'Choose statement'],
    ] as const)('descarta la vista previa anterior al cambiar de fichero (%s)', async (locale, confirm, change, choose) => {
        window.history.replaceState(null, '', '/portfolio?importar=1');
        const newerRows = [{ ...rows[0], ticker: 'NEW', quantity: 2 }];
        let finish!: (result: typeof prior) => void;
        vi.mocked(previewBrokerImport).mockReset().mockResolvedValueOnce(prior)
            .mockRejectedValueOnce(new Error('Fixture: B could not be read'))
            .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
        vi.mocked(commitBrokerImport).mockReset().mockResolvedValue({ success: true, imported_count: 1, duplicates_skipped: 0, message: '' });
        render(<LocaleProvider locale={locale}><ImportBrokerButton /></LocaleProvider>);
        await screen.findByRole('dialog');
        const input = document.querySelector('input[type=file]')!;
        const pick = (filename: string) => fireEvent.change(input, { target: { files: [new File(['fixture'], filename)] } });
        await act(async () => { pick('extracto-A.csv'); });
        expect(await screen.findByText('extracto-A.csv')).toBeVisible();
        expect(screen.getByRole('button', { name: confirm })).toBeEnabled();

        fireEvent.click(screen.getByRole('button', { name: change }));
        expect(screen.queryByRole('button', { name: confirm })).not.toBeInTheDocument();
        await act(async () => { pick('extracto-B.csv'); });
        expect(await screen.findByRole('alert')).toHaveTextContent('Fixture: B could not be read');
        expect(screen.queryByText('extracto-A.csv')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: confirm })).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: new RegExp(`^${choose}`) })).toBeEnabled();
        expect(commitBrokerImport).not.toHaveBeenCalled();

        fireEvent.change(input, { target: { files: [new File(['fixture'], 'extracto-C.csv')] } });
        expect(screen.queryByRole('button', { name: confirm })).not.toBeInTheDocument();
        await act(async () => finish({ ...prior, preview_items: newerRows }));
        expect(await screen.findByText('extracto-C.csv')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: confirm }));
        await waitFor(() => expect(commitBrokerImport).toHaveBeenCalledExactlyOnceWith(newerRows, 'extracto-C.csv'));
        expect(vi.mocked(previewBrokerImport).mock.calls.map(([f]) => (f.get('file') as File).name))
            .toEqual(['extracto-A.csv', 'extracto-B.csv', 'extracto-C.csv']);
    });

    it.each([
        ['es', 'Importar 1 operaciones'], ['en', 'Import 1 trades'],
    ] as const)('limpia incluso si el evento de selección llega directamente (%s)', async (locale, confirm) => {
        window.history.replaceState(null, '', '/portfolio?importar=1');
        vi.mocked(previewBrokerImport).mockReset().mockResolvedValueOnce(prior).mockRejectedValueOnce(new Error('Fixture: B could not be read'));
        vi.mocked(commitBrokerImport).mockClear();
        render(<LocaleProvider locale={locale}><ImportBrokerButton /></LocaleProvider>);
        await screen.findByRole('dialog');
        const input = document.querySelector('input[type=file]')!;
        const pick = (filename: string) => fireEvent.change(input, { target: { files: [new File(['fixture'], filename)] } });
        await act(async () => { pick('extracto-A.csv'); });
        expect(screen.getByRole('button', { name: confirm })).toBeEnabled();
        await act(async () => { pick('extracto-B.csv'); });
        expect(await screen.findByRole('alert')).toBeVisible();
        expect(screen.queryByRole('button', { name: confirm })).not.toBeInTheDocument();
        expect(screen.queryByText('extracto-A.csv')).not.toBeInTheDocument();
        expect(commitBrokerImport).not.toHaveBeenCalled();
    });
});
