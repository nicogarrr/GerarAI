import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { LocaleProvider } from '@/lib/i18n/client';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { NewsSummary } from '@/components/research/NewsSummary';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';

// IntersectionObserver que dispara al observar (jsdom no lo implementa).
class IO {
    cb: IntersectionObserverCallback;
    constructor(cb: IntersectionObserverCallback) { this.cb = cb; }
    observe() { this.cb([{ isIntersecting: true } as IntersectionObserverEntry], this as unknown as IntersectionObserver); }
    unobserve() {}
    disconnect() {}
}
(globalThis as unknown as { IntersectionObserver: typeof IO }).IntersectionObserver = IO as never;

const JAPANESE = '日本の企業が決算を発表';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const payload = (text: string, target: string) => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ status: 'translated', text, target_language: target, machine_translation: true }),
} as Response);

beforeEach(() => {
    fetchMock.mockReset();
});

describe('traducción bajo demanda: el locale manda (revisor v3, fixtures)', () => {
    it('ExternalNewsHeadline: cambiar de idioma vuelve a pedir (pending por titular+locale) y no muestra texto de otro idioma', async () => {
        // Original japonés resuelto en ES; la caché modular sobrevive al cambio
        // de idioma (router.refresh no la vacía): hay que pedir el EN.
        fetchMock.mockImplementation(() => payload('La empresa japonesa anuncia resultados', 'es'));
        const esView = render(<LocaleProvider locale="es"><ExternalNewsHeadline headline={JAPANESE} /></LocaleProvider>);
        await screen.findByText('La empresa japonesa anuncia resultados');
        expect(fetchMock).toHaveBeenCalledTimes(1);
        esView.unmount();

        // EN con respuesta que declara es: NO se muestra (autoridad: target_language).
        const enView = render(<LocaleProvider locale="en"><ExternalNewsHeadline headline={JAPANESE} /></LocaleProvider>);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(screen.queryByText('La empresa japonesa anuncia resultados')).toBeNull());
        enView.unmount();

        // EN con respuesta en (otro titular japonés, clave de caché distinta): se muestra.
        fetchMock.mockImplementation(() => payload('Japanese company reports earnings', 'en'));
        render(<LocaleProvider locale="en"><ExternalNewsHeadline headline="別の日本語の見出し" /></LocaleProvider>);
        await screen.findByText('Japanese company reports earnings');
        expect(fetchMock).toHaveBeenCalledTimes(3);
    });

    it('NewsSummary: una respuesta translated con target_language distinto del locale no se pinta', async () => {
        fetchMock.mockImplementation(() => payload('Resumen en español', 'es'));
        const event = {
            id: 7, title: 'Japan Inc posts results', summary: 'La empresa japonesa anunció los resultados del trimestre de hoy.', source: 'Yahoo',
        } as unknown as ResearchNewsEvent;
        render(<LocaleProvider locale="en"><NewsSummary event={event} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: /translate/i }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(screen.queryByText('Resumen en español')).toBeNull());
        // El fallo se anuncia, no se finge traducción.
        await screen.findByRole('status');
    });
});

describe('v4: estado por {eventId, original, locale} (revisor, fixtures)', () => {
    it('NewsSummary: rerender EN del mismo evento no pinta la traducción ES ni su etiqueta', async () => {
        const event = {
            id: 9, title: 'Japan Inc posts results', summary: 'La empresa japonesa anunció los resultados del trimestre.',
            source: 'Yahoo',
            summary_translation: { text: 'Resumen ya traducido al español', target_language: 'es', machine_translation: true },
        } as unknown as ResearchNewsEvent;
        const { rerender } = render(<LocaleProvider locale="es"><NewsSummary event={event} /></LocaleProvider>);
        await screen.findByText('Resumen ya traducido al español');
        // Mismo evento, rerender en EN (router.refresh no vacía el estado):
        // la traducción ES y su etiqueta automática desaparecen.
        rerender(<LocaleProvider locale="en"><NewsSummary event={event} /></LocaleProvider>);
        await waitFor(() => expect(screen.queryByText('Resumen ya traducido al español')).toBeNull());
        expect(screen.queryByText('Machine translation', { exact: false })).toBeNull();
        expect(screen.getByText('La empresa japonesa anunció los resultados del trimestre.')).toBeInTheDocument();
    });

    it('NewsHeadline: una fila reutilizada con otro evento no hereda la traducción', async () => {
        const eventA = {
            id: 21, title: 'Apple reports earnings growth', ticker: 'AAPL', source: 'Yahoo', url: 'https://x.example/a',
            headline_from_source: true, related_tickers: [],
            headline_translation: { text: 'Apple anuncia crecimiento de resultados', target_language: 'es', machine_translation: true },
        } as unknown as ResearchNewsEvent;
        const eventB = {
            id: 22, title: 'Inditex bate las previsiones del año', ticker: 'ITX', source: 'Yahoo', url: 'https://x.example/b',
            headline_from_source: true, related_tickers: [],
        } as unknown as ResearchNewsEvent;
        const { NewsHeadline } = await import('@/components/research/NewsHeadline');
        const { rerender } = render(<LocaleProvider locale="es"><NewsHeadline event={eventA} /></LocaleProvider>);
        await screen.findByText('Apple anuncia crecimiento de resultados');
        rerender(<LocaleProvider locale="es"><NewsHeadline event={eventB} /></LocaleProvider>);
        await waitFor(() => expect(screen.queryByText('Apple anuncia crecimiento de resultados')).toBeNull());
        expect(screen.getByText('Inditex bate las previsiones del año')).toBeInTheDocument();
    });
});

describe('v5: carreras y rearme del efecto (revisor, fixtures)', () => {
    it('NewsSummary: una respuesta tardía de otro locale no reemplaza la traducción activa ni el busy', async () => {
        let resolveEs!: (v: unknown) => void;
        let resolveEn!: (v: unknown) => void;
        fetchMock
            .mockImplementationOnce(() => new Promise((r) => { resolveEs = r; }))
            .mockImplementationOnce(() => new Promise((r) => { resolveEn = r; }));
        const event = {
            id: 11, title: 'Japan Inc posts results', summary: `${JAPANESE} の詳細な続きです.`, source: 'Yahoo',
        } as unknown as ResearchNewsEvent;
        const { rerender } = render(<LocaleProvider locale="es"><NewsSummary event={event} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Traducir' }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        // ES pendiente → cambio a EN → POST EN pendiente.
        rerender(<LocaleProvider locale="en"><NewsSummary event={event} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Translate' }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
        // Resuelve EN primero y se pinta.
        resolveEn({ ok: true, json: () => Promise.resolve({ status: 'translated', text: 'English summary of the results', target_language: 'en' }) });
        await screen.findByText('English summary of the results');
        // Resuelve ES tarde: NO reemplaza el slot activo ni borra el texto EN.
        resolveEs({ ok: true, json: () => Promise.resolve({ status: 'translated', text: 'Resumen en español', target_language: 'es' }) });
        await waitFor(() => expect(screen.queryByText('Resumen en español')).toBeNull());
        expect(screen.getByText('English summary of the results')).toBeInTheDocument();
    });

    it('NewsHeadline: si cambia el original conservando id/locale, el efecto se rearma y pide de nuevo', async () => {
        let resolveFirst!: (v: unknown) => void;
        fetchMock
            .mockImplementationOnce(() => new Promise((r) => { resolveFirst = r; }))
            .mockImplementation(() => payload('Segundo titular traducido', 'es'));
        const { NewsHeadline } = await import('@/components/research/NewsHeadline');
        const base = { id: 31, ticker: 'AAPL', source: 'Yahoo', url: 'https://x.example/a', headline_from_source: true, related_tickers: [] };
        const { rerender } = render(
            <LocaleProvider locale="es"><NewsHeadline event={{ ...base, title: 'Apple reports earnings growth' } as unknown as ResearchNewsEvent} /></LocaleProvider>,
        );
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        // Mismo id y locale, original distinto (nueva versión del titular) y la
        // primera petición aún en vuelo: el efecto debe rearmarse y pedir otra vez.
        rerender(
            <LocaleProvider locale="es"><NewsHeadline event={{ ...base, title: 'Microsoft unveils quarterly results' } as unknown as ResearchNewsEvent} /></LocaleProvider>,
        );
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
        resolveFirst({ ok: true, json: () => Promise.resolve({ status: 'translated', text: 'Texto del primer titular', target_language: 'es' }) });
        await screen.findByText('Segundo titular traducido');
        await waitFor(() => expect(screen.queryByText('Texto del primer titular')).toBeNull());
    });
});

describe('v6: identidad de petición (revisor, fixture)', () => {
    it('NewsSummary: ES1 pendiente → EN → ES → ES2 resuelto; el error tardío de ES1 no borra ES2', async () => {
        let rejectEs1!: (e: unknown) => void;
        let resolveEs2!: (v: unknown) => void;
        fetchMock
            .mockImplementationOnce(() => new Promise((_, rej) => { rejectEs1 = rej; }))
            .mockImplementationOnce(() => new Promise((r) => { resolveEs2 = r; }));
        const event = {
            id: 13, title: 'Japan Inc posts results', summary: `${JAPANESE} の詳細な続きです.`, source: 'Yahoo',
        } as unknown as ResearchNewsEvent;
        const { rerender } = render(<LocaleProvider locale="es"><NewsSummary event={event} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Traducir' }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        // Cambio a EN y vuelta a ES: el POST ES2 se emite y resuelve bien.
        rerender(<LocaleProvider locale="en"><NewsSummary event={event} /></LocaleProvider>);
        rerender(<LocaleProvider locale="es"><NewsSummary event={event} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Traducir' }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
        resolveEs2({ ok: true, json: () => Promise.resolve({ status: 'translated', text: 'Resumen correcto en español', target_language: 'es' }) });
        await screen.findByText('Resumen correcto en español');
        // El error tardío de ES1 NO borra la traducción correcta de ES2.
        rejectEs1(new Error('tarde'));
        await waitFor(() => expect(screen.queryByRole('status')).toBeNull());
        expect(screen.getByText('Resumen correcto en español')).toBeInTheDocument();
    });
});
