import { PassThrough } from 'node:stream';
import { renderToPipeableStream } from 'react-dom/server.node';
import { describe, expect, it, vi } from 'vitest';

import { NewsFeedSection } from '@/app/(root)/research/news/NewsFeedSection';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';
import type { TickerContext } from '@/lib/actions/ticker-context.actions';
import { createTranslator } from '@/lib/i18n/translate';

const getResearchNews = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/research.actions', () => ({ getResearchNews }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getLocale: async () => 'es',
}));

const item: ResearchNewsEvent = {
    id: 1, title: 'Resultados de la empresa de prueba', source: 'Fuente de prueba',
    ticker: 'MSFT', date: '2026-11-17T10:00:00Z', url: null,
    event_type: 'earnings', materiality_score: 8, impact_direction: 'positive',
    requires_update: true, headline_from_source: false,
};

describe('Noticias: el titular no depende de la cartera fuera de «Para ti»', () => {
    it.each([null, 'empresa', 'gobierno'] as const)('entrega el titular y el enlace antes de las etiquetas: %s', async lane => {
        getResearchNews.mockClear();
        getResearchNews.mockResolvedValue([item]);
        let release!: (value: TickerContext) => void;
        const tickerContextPromise = new Promise<TickerContext>(resolve => { release = resolve; });
        const output = new PassThrough();
        let html = '';
        let initial = '';
        const complete = new Promise<void>((resolve, reject) => {
            output.on('data', chunk => {
                html += chunk.toString();
                if (!initial && html.includes(item.title)) {
                    initial = html;
                    release({
                        portfolioTickers: ['MSFT', 'NO_PUBLICAR'],
                        watchlistTickers: ['MSFT'],
                        availability: { portfolio: true, watchlist: true },
                    });
                }
            });
            output.on('end', resolve).on('error', reject);
            const stream = renderToPipeableStream(
                <main>
                    <NewsFeedSection lane={lane} ticker={null} page={1} tickerContextPromise={tickerContextPromise} />
                </main>,
                { onShellReady: () => stream.pipe(output), onError: reject },
            );
        });
        await complete;
        expect(initial).toContain('href="/research/MSFT"');
        expect(initial).not.toContain('En cartera');
        expect(initial).not.toContain('En watchlist');
        expect(html).toContain('En cartera');
        expect(html).toContain('En watchlist');
        expect(html).not.toContain('NO_PUBLICAR');
        expect(getResearchNews).toHaveBeenCalledTimes(1);
    });
    it('una noticia macro sin ticker termina sin esperar al contexto', async () => {
        getResearchNews.mockResolvedValue([{ ...item, ticker: null, news_lane: 'macro' }]);
        const tickerContextPromise = new Promise<TickerContext>(() => undefined);
        const output = new PassThrough();
        let html = '';
        await new Promise<void>((resolve, reject) => {
            output.on('data', chunk => { html += chunk.toString(); });
            output.on('end', resolve).on('error', reject);
            const stream = renderToPipeableStream(
                <NewsFeedSection lane="macro" ticker={null} page={1} tickerContextPromise={tickerContextPromise} />,
                { onShellReady: () => stream.pipe(output), onError: reject },
            );
        });
        expect(html).toContain(item.title);
        expect(html).not.toContain('En cartera');
        expect(html).not.toContain('En watchlist');
    });
});
