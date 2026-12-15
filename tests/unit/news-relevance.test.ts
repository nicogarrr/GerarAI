import { describe, expect, it } from 'vitest';

import { isFinanciallyRelevant } from '@/lib/newsRelevance';

// Titulares sin compañía («Mercado general») solo se muestran si hablan de
// mercados, economía o empresas: lista determinista, sin modelo.

describe('isFinanciallyRelevant', () => {
    it('con compañía asociada es relevante si no es ruido no financiero', () => {
        expect(isFinanciallyRelevant({ headline: 'Tesla presenta resultados', related: 'TSLA' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'Cualquier titular', related: ' tsla ' })).toBe(true);
    });

    it('la asociación no cuela lifestyle, sucesos ni reseñas de videojuego', () => {
        expect(isFinanciallyRelevant({ headline: 'Microsoft Xbox game review: a stunning adventure', related: 'MSFT' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Reseña del nuevo videojuego de Microsoft', related: 'MSFT' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Parenting coach who worked at Apple shares tips', related: 'AAPL' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Tragedia: dos víctimas en la carretera', related: 'TSLA' })).toBe(false);
        // Con señal financiera o directivo, sí entra.
        expect(isFinanciallyRelevant({ headline: 'Microsoft game sales surge, revenue beats forecasts', related: 'MSFT' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'Microsoft CEO dies at 70', related: 'MSFT' })).toBe(true);
    });

    it('término financiero en el titular: relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Fed raises interest rates amid inflation' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'El IBEX sube por los resultados bancarios' })).toBe(true);
    });

    it('término financiero solo en el resumen: relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Un anuncio importante', summary: 'The company declared a dividend.' })).toBe(
            true,
        );
    });

    it('consejos de vida que mencionan dinero no son noticia de mercado', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach shares tips to raise kids on a budget' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Cómo ahorrar en la crianza de los peques' })).toBe(false);
    });

    it('consejos de vida que sí hablan de mercados pasan el filtro', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach explains inflation to families' })).toBe(true);
    });

    it('consejos de carrera sin señal de mercado se descartan aunque citen a un CEO', () => {
        expect(isFinanciallyRelevant({
            headline: "Don't make yourself indispensable at work, says expert",
            summary: 'Career advice from a CEO',
        })).toBe(false);
        expect(isFinanciallyRelevant({
            headline: 'Tech layoffs hit the job market as the economy cools',
            summary: '',
        })).toBe(true);
    });

    it('titular sin relación con mercados: no relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Helicopter tours over the canyon reopen' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Local team wins the championship final' })).toBe(false);
    });
});

describe('lifestyle con una señal fuerte de mercado', () => {
    it('conserva career advice cuando la señal está en el titular', () => {
        expect(isFinanciallyRelevant({ headline: 'Career advice for graduates as Fed raises interest rates' })).toBe(true);
    });

    it('conserva career advice cuando la señal solo está en el resumen', () => {
        expect(isFinanciallyRelevant({ headline: 'Career advice for graduates', summary: 'The Fed raises interest rates.' })).toBe(true);
    });

    it('conserva el ejemplo de inflación del comentario', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach explains inflation' })).toBe(true);
    });

    it('tolera artículos vacíos y una asociación en blanco sin inventar relevancia', () => {
        expect(isFinanciallyRelevant({})).toBe(false);
        expect(isFinanciallyRelevant({ related: ' ' })).toBe(false);
    });
});

describe('ruido asociado a empresa en cartera (auditoría 4f486e06)', () => {
    it('career/lifestyle no entra por related', () => {
        expect(isFinanciallyRelevant({
            headline: 'Career expert shares tips for graduates', related: 'MSFT',
        })).toBe(false);
        expect(isFinanciallyRelevant({
            headline: "Don't make yourself indispensable at work, says expert",
            summary: 'Career advice from a CEO', related: 'AAPL',
        })).toBe(false);
    });

    it('el boilerplate genérico del resumen no rescata reseña ni suceso', () => {
        expect(isFinanciallyRelevant({
            headline: 'Microsoft Xbox game review: a stunning adventure',
            summary: 'Microsoft shares rose this quarter, analysts said.',
            related: 'MSFT',
        })).toBe(false);
        expect(isFinanciallyRelevant({
            headline: 'Man killed in crash near Apple store',
            summary: 'Apple stock was little changed in the market.',
            related: 'AAPL',
        })).toBe(false);
    });

    it('hecho material específico sí entra', () => {
        expect(isFinanciallyRelevant({
            headline: 'Fire at TSMC plant', summary: 'Production halted.',
            related: 'TSM',
        })).toBe(true);
        expect(isFinanciallyRelevant({
            headline: 'Microsoft CEO dies at 70', related: 'MSFT',
        })).toBe(true);
    });
});

describe('paridad con backend (auditoría a05b9d3f)', () => {
    it('best games / temporada / dieta / hospitalizado no entran por related', () => {
        expect(isFinanciallyRelevant({ headline: 'Best Xbox games to play this weekend', related: 'MSFT' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Review: the new season of the Microsoft series', related: 'MSFT' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Fashion diet tips from a celebrity chef', related: 'AAPL' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Worker hospitalised after incident near Apple store', related: 'AAPL' })).toBe(false);
    });

    it('el directivo solo rescata el suceso, no la boda del CEO', () => {
        expect(isFinanciallyRelevant({ headline: 'Microsoft CEO wedding draws celebrity guests', related: 'MSFT' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Microsoft president dies at 70', related: 'MSFT' })).toBe(true);
    });
});

describe('ruido consumo/deporte/tiempo (ronda 1215b, paridad backend)', () => {
    it('no entra por related aunque su vocabulario active el rescate', () => {
        expect(isFinanciallyRelevant({ headline: 'Weather forecast: rain this weekend', related: 'AAPL' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Best Black Friday deals on Apple Watch', summary: 'Sales start Friday.', related: 'AAPL' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Disney wins the championship game', related: 'DIS' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Vuelos baratos a Londres este verano', related: 'IAG' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Números ganadores de la lotería de Navidad', related: 'MSFT' })).toBe(false);
    });

    it('hecho duro de resultados sí entra', () => {
        expect(isFinanciallyRelevant({ headline: 'Amazon Prime Day revenue jumps, guidance raised', related: 'AMZN' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'Nike shares rise after earnings beat', related: 'NKE' })).toBe(true);
    });
});
