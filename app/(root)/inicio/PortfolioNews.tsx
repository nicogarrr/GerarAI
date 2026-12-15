import { after } from 'next/server';

import NewsSection from '@/components/NewsSection';
import { warmRecommendations } from '@/lib/actions/recommendations.actions';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';

/**
 * Noticias de Inicio: solo de la cartera del usuario (decisión 29-oct-2026,
 * vista Noticias por acción). Degradación honesta: sin cartera, lista general
 * como antes. Los tickers se leen DENTRO del <Suspense> de las noticias: antes
 * la página entera esperaba a leer todas las posiciones y la watchlist antes
 * del primer byte, aunque solo las usa esta sección del final.
 */
export async function PortfolioNews() {
    const { portfolioTickers, watchlistTickers } = await getTickerContext().catch(() => ({ portfolioTickers: [] as string[], watchlistTickers: [] as string[], availability: { portfolio: false, watchlist: false } }));
    // Precalentado de /recomendaciones: el lote en frío tarda 20-50 s y
    // la primera pasada caía a «el motor no responde». Tras responder,
    // sin bloquear Inicio, se pide el mismo universo (cartera +
    // watchlist, el orden y el tope de 60 los aplica la acción igual
    // que la página): el motor calcula en fondo por trozos y al abrir
    // Recomendaciones el ranking está caliente o con parcial útil.
    const universe = [...portfolioTickers, ...watchlistTickers];
    if (universe.length > 0) {
        after(() => warmRecommendations(universe));
    }
    return <NewsSection symbols={portfolioTickers.length ? portfolioTickers : undefined} />;
}
