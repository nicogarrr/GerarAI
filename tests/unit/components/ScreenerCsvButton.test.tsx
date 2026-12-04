import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/download-blob', () => ({ downloadBlob: vi.fn() }));

import { downloadBlob } from '@/lib/download-blob';
import ScreenerCsvButton from '@/components/screener/ScreenerCsvButton';

const mockDownload = vi.mocked(downloadBlob);

const rows = [
    {
        symbol: 'AAPL', name: 'Apple', price: 150.5, currency: 'USD', priceDate: '2026-12-03',
        changePercent: null, marketCap: 2e12, sector: 'Information Technology', exchange: 'NASDAQ', type: 'Stock',
    },
] as never;

async function blobText(blob: Blob): Promise<string> {
    return await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.readAsText(blob);
    });
}

describe('ScreenerCsvButton', () => {
    beforeEach(() => vi.clearAllMocks());

    it('es: etiqueta, descarga con BOM, ; y coma decimal', async () => {
        render(<ScreenerCsvButton rows={rows} sector="Information Technology" locale="es" />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar CSV' }));
        expect(mockDownload).toHaveBeenCalledTimes(1);
        const [filename, blob] = mockDownload.mock.calls[0];
        expect(filename).toMatch(/^screener-information-technology-\d{4}-\d{2}-\d{2}\.csv$/);
        expect((blob as Blob).type).toBe('text/csv;charset=utf-8');
        const text = await blobText(blob as Blob);
        expect(text.split('\r\n')[1]).toBe('AAPL;Apple;150,5;USD;2026-12-03;;2000000000000;Information Technology;NASDAQ;Stock');
    });

    it('el fichero empieza por el BOM UTF-8 (EF BB BF) para que Excel lea los acentos', async () => {
        render(<ScreenerCsvButton rows={rows} sector="Energy" locale="es" />);
        fireEvent.click(screen.getByRole('button', { name: 'Exportar CSV' }));
        const bytes = await new Promise<Uint8Array>((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
            reader.readAsArrayBuffer(mockDownload.mock.calls[0][1] as Blob);
        });
        expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
    });

    it('en: etiqueta en inglés y coma como delimitador', async () => {
        render(<ScreenerCsvButton rows={rows} sector="Energy" locale="en" />);
        fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }));
        const text = await blobText(mockDownload.mock.calls[0][1] as Blob);
        expect(text.split('\r\n')[0].startsWith('Ticker,Name,')).toBe(true);
    });

    it('sin filas el botón está deshabilitado y no descarga', () => {
        render(<ScreenerCsvButton rows={[]} sector="Energy" locale="es" />);
        const button = screen.getByRole('button', { name: 'Exportar CSV' });
        expect(button).toBeDisabled();
        fireEvent.click(button);
        expect(mockDownload).not.toHaveBeenCalled();
    });
});
