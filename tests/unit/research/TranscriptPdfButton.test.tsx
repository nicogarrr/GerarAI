import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TranscriptPdfButton from '@/components/research/TranscriptPdfButton';

const fetchMock = vi.fn();
const createUrl = vi.fn(() => 'blob:pdf');
const revokeUrl = vi.fn();
let clicked: HTMLAnchorElement[] = [];

beforeEach(() => {
  fetchMock.mockReset();
  createUrl.mockClear();
  revokeUrl.mockClear();
  clicked = [];
  vi.stubGlobal('fetch', fetchMock);
  URL.createObjectURL = createUrl;
  URL.revokeObjectURL = revokeUrl;
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push(this);
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const okPdf = () => ({ ok: true, status: 200, blob: async () => new Blob(['%PDF']) }) as unknown as Response;
const button = () => screen.getByRole('button', { name: 'Transcripción (PDF)' });

describe('TranscriptPdfButton', () => {
  it('descarga el PDF con nombre estable y libera la URL', async () => {
    fetchMock.mockResolvedValue(okPdf());
    render(<TranscriptPdfButton ticker="A/B C" />);
    fireEvent.click(button());
    await waitFor(() => expect(clicked).toHaveLength(1));
    expect(fetchMock).toHaveBeenCalledWith('/api/transcripts/A%2FB%20C/pdf', { cache: 'no-store', signal: expect.any(AbortSignal) });
    expect(clicked[0].download).toBe('transcripcion-a_b_c.pdf');
    expect(clicked[0].href).toBe('blob:pdf');
    expect(revokeUrl).toHaveBeenCalledWith('blob:pdf');
    expect(screen.getByRole('status')).toHaveTextContent('');
    expect(document.querySelector('a[download]')).toBeNull();
  });

  it('404: avisa en la página y no descarga nada', async () => {
    fetchMock.mockResolvedValue(new Response('{}', { status: 404 }));
    render(<TranscriptPdfButton ticker="ZZZ" />);
    fireEvent.click(button());
    expect(await screen.findByText('Este ticker aún no tiene transcripción oficial.')).toBeInTheDocument();
    expect(clicked).toHaveLength(0);
    expect(createUrl).not.toHaveBeenCalled();
    expect(button()).toBeEnabled();
  });

  it('503 o red caída: error distinto del 404, sin descarga', async () => {
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 503 }));
    render(<TranscriptPdfButton ticker="ZZZ" />);
    fireEvent.click(button());
    expect(await screen.findByText('No se pudo descargar la transcripción. Inténtalo de nuevo.')).toBeInTheDocument();
    expect(screen.queryByText('Este ticker aún no tiene transcripción oficial.')).toBeNull();
    fetchMock.mockRejectedValueOnce(new Error('offline'));
    fireEvent.click(button());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('No se pudo descargar la transcripción. Inténtalo de nuevo.')).toBeInTheDocument();
    expect(clicked).toHaveLength(0);
  });

  it('mientras descarga queda deshabilitado y un segundo clic no repite la petición', async () => {
    let resolve!: (r: Response) => void;
    fetchMock.mockReturnValue(new Promise<Response>((r) => { resolve = r; }));
    render(<TranscriptPdfButton ticker="AAPL" />);
    fireEvent.click(button());
    await waitFor(() => expect(button()).toBeDisabled());
    fireEvent.click(button());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    resolve(okPdf());
    await waitFor(() => expect(button()).toBeEnabled());
    expect(clicked).toHaveLength(1);
  });

  it('un acierto posterior borra el aviso anterior', async () => {
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 404 }));
    render(<TranscriptPdfButton ticker="AAPL" />);
    fireEvent.click(button());
    await screen.findByText('Este ticker aún no tiene transcripción oficial.');
    fetchMock.mockResolvedValueOnce(okPdf());
    fireEvent.click(button());
    await waitFor(() => expect(clicked).toHaveLength(1));
    expect(screen.queryByText('Este ticker aún no tiene transcripción oficial.')).toBeNull();
  });
});
