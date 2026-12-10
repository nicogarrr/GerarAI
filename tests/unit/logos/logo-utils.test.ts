/**
 * Tests de las utilidades puras de logos, badges de ticker y resumen de
 * cartera. Antes de este PR ningun test importaba estos modulos (cobertura
 * 0 % en la suite vitest); aqui se fija el comportamiento documentado en
 * cada cabecera: blank por ratio de contenido, glifo claro sobre
 * transparente (onDark), recorte con respiro de 2px, normalizacion BRK.B ->
 * BRK-B, cadena de fuentes FMP -> /api/logo, badge solo con posicion abierta
 * y ventanas de NAV por fechas de calendario.
 */
import { describe, expect, it } from 'vitest';

import { analyzeLogoPixels } from '@/lib/logo-analysis';
import { companyDomainFor, normalizeLogoTicker, COMPANY_DOMAINS } from '@/lib/logos/company-domains';
import { logoSources, DARK_LOGO_BACKGROUND } from '@/lib/logos/logo-sources';
import { openPositionTickers, tickerBadgesFor, TICKER_BADGE_LABELS, TICKER_BADGE_LABELS_EN } from '@/lib/ticker-badges';
import { sumCashByCurrency } from '@/lib/portfolio-cash';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { windowNav } from '@/lib/portfolio-nav';

/** Imagen RGBA sintetica: fn(x, y) devuelve [r, g, b, a] del pixel. */
function makeImage(width: number, height: number, fn: (x: number, y: number) => [number, number, number, number]) {
    const data = new Uint8ClampedArray(width * height * 4);
    for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
            const i = (y * width + x) * 4;
            const [r, g, b, a] = fn(x, y);
            data[i] = r; data[i + 1] = g; data[i + 2] = b; data[i + 3] = a;
        }
    }
    return data;
}

const WHITE = [255, 255, 255, 255] as [number, number, number, number];
const CLEAR = [0, 0, 0, 0] as [number, number, number, number];
const RED = [200, 30, 30, 255] as [number, number, number, number];

describe('analyzeLogoPixels', () => {
    it('declara blank un PNG 100% blanco opaco (placeholder invisible)', () => {
        const data = makeImage(20, 20, () => WHITE);
        const out = analyzeLogoPixels(20, 20, data);
        expect(out.blank).toBe(true);
        expect(out.contentRatio).toBe(0);
        expect(out.background).toBeNull();
        expect(out.onDark).toBe(false);
        expect(out.bbox).toEqual({ x: 0, y: 0, w: 20, h: 20 });
    });

    it('declara blank un PNG 100% transparente', () => {
        const data = makeImage(10, 10, () => CLEAR);
        const out = analyzeLogoPixels(10, 10, data);
        expect(out.blank).toBe(true);
        expect(out.contentRatio).toBe(0);
    });

    it('glifo blanco sobre transparente NO es blank y pide fondo oscuro (onDark)', () => {
        // Mitad derecha glifo blanco opaco, mitad izquierda transparente (esquina transparente).
        const data = makeImage(20, 20, (x) => (x >= 10 ? WHITE : CLEAR));
        const out = analyzeLogoPixels(20, 20, data);
        expect(out.blank).toBe(false);
        expect(out.onDark).toBe(true);
        expect(out.background).toBeNull();
        expect(out.contentRatio).toBeCloseTo(0.5, 5);
        // Recorte al glifo con respiro de 2px: x 10..19 -> bbox x=8, w=min(20, 19+1+2)-8=12.
        expect(out.bbox).toEqual({ x: 8, y: 0, w: 12, h: 20 });
    });

    it('glifo blanco sobre transparente con esquina opaca: color de fondo y onDark=false', () => {
        const data = makeImage(20, 20, (x, y) => {
            if (x === 0 && y === 0) return [10, 20, 30, 255]; // esquina del logo original
            return x < 10 ? WHITE : CLEAR;
        });
        const out = analyzeLogoPixels(20, 20, data);
        expect(out.blank).toBe(false);
        expect(out.background).toBe('rgb(10, 20, 30)');
        expect(out.onDark).toBe(false);
    });

    it('logo de color con margen blanco horneado: recorta a la caja de contenido + 2px', () => {
        // Contenido rojo en el bloque x 5..9, y 6..10; el resto blanco opaco.
        const data = makeImage(30, 30, (x, y) => (x >= 5 && x <= 9 && y >= 6 && y <= 10 ? RED : WHITE));
        const out = analyzeLogoPixels(30, 30, data);
        expect(out.blank).toBe(false);
        expect(out.onDark).toBe(false);
        expect(out.background).toBe('rgb(255, 255, 255)');
        expect(out.bbox).toEqual({ x: 3, y: 4, w: 9, h: 9 }); // 5-2 .. 9+1+2 / 6-2 .. 10+1+2
    });

    it('contenido por debajo del 2% se considera placeholder (blank)', () => {
        // 4 px rojos en una imagen de 20x20 = 1% < 2%.
        const data = makeImage(20, 20, (x, y) => (x < 2 && y < 2 ? RED : WHITE));
        const out = analyzeLogoPixels(20, 20, data);
        expect(out.blank).toBe(true);
    });

    it('alfa por debajo del umbral cuenta como transparente', () => {
        // Todo "casi transparente" (alfa 5 < OPAQUE=10): sin contenido.
        const data = makeImage(10, 10, () => [200, 30, 30, 5]);
        const out = analyzeLogoPixels(10, 10, data);
        expect(out.blank).toBe(true);
    });
});

describe('company-domains', () => {
    it('normaliza BRK.B -> BRK-B como guarda la app', () => {
        expect(normalizeLogoTicker('brk.b')).toBe('BRK-B');
        expect(normalizeLogoTicker(' BRK-A ')).toBe('BRK-A');
        expect(normalizeLogoTicker('aapl')).toBe('AAPL');
        expect(normalizeLogoTicker('AENA.MC')).toBe('AENA.MC');
    });

    it('resuelve dominios de la lista cerrada y devuelve null fuera de ella', () => {
        expect(companyDomainFor('aapl')).toBe('apple.com');
        expect(companyDomainFor('BRK.B')).toBe('berkshirehathaway.com');
        expect(companyDomainFor('AENA')).toBe('aena.es');
        expect(companyDomainFor('NO-EXISTE')).toBeNull();
    });

    it('los valores de la lista son dominios, nunca URLs (sin SSRF)', () => {
        for (const domain of Object.values(COMPANY_DOMAINS)) {
            expect(domain).not.toMatch(/\/|https?:/);
        }
    });
});

describe('logoSources', () => {
    it('cadena FMP -> /api/logo para un ticker pelado, con variante .MC', () => {
        expect(logoSources('AAPL')).toEqual([
            'https://financialmodelingprep.com/image-stock/AAPL.png',
            'https://financialmodelingprep.com/image-stock/AAPL.MC.png',
            '/api/logo/AAPL',
        ]);
    });

    it('un ticker con sufijo de bolsa no paga la variante .MC', () => {
        expect(logoSources('AENA.MC')).toEqual([
            'https://financialmodelingprep.com/image-stock/AENA.MC.png',
            '/api/logo/AENA.MC',
        ]);
    });

    it('rechaza vacios y pares de divisa (EUR/USD no es un ticker)', () => {
        expect(logoSources('')).toEqual([]);
        expect(logoSources('   ')).toEqual([]);
        expect(logoSources('EUR/USD')).toEqual([]);
        expect(logoSources('EUR-USD')).toEqual([]);
    });

    it('codifica el ticker en la URL', () => {
        const sources = logoSources('BRK-B');
        expect(sources[0]).toContain('BRK-B.png');
        expect(sources.at(-1)).toBe('/api/logo/BRK-B');
    });

    it('expone el fondo oscuro para glifos claros', () => {
        expect(DARK_LOGO_BACKGROUND).toBe('rgb(24, 24, 27)');
    });
});

describe('ticker-badges', () => {
    it('solo quantity numerica y no nula es posicion abierta (0 y null no)', () => {
        const tickers = openPositionTickers([
            { ticker: 'asts', quantity: 12 },
            { ticker: 'ibg', quantity: 0 },
            { ticker: 'uber', quantity: null },
            { ticker: 'pltr', quantity: Number.NaN },
            { ticker: 'rklb', quantity: -3 },
            { ticker: '  ', quantity: 7 },
        ]);
        expect(tickers).toEqual(['ASTS', 'RKLB']);
    });

    it('badges en orden estable: cartera primero, luego watchlist', () => {
        const portfolio = new Set(['ASTS']);
        const watchlist = new Set(['ASTS', 'NU']);
        expect(tickerBadgesFor('asts', portfolio, watchlist)).toEqual(['portfolio', 'watchlist']);
        expect(tickerBadgesFor('NU', portfolio, watchlist)).toEqual(['watchlist']);
        expect(tickerBadgesFor('TSLA', portfolio, watchlist)).toEqual([]);
        expect(tickerBadgesFor(' ', portfolio, watchlist)).toEqual([]);
    });

    it('etiquetas ES/EN estables para ambos badges', () => {
        expect(TICKER_BADGE_LABELS).toEqual({ portfolio: 'En cartera', watchlist: 'En watchlist' });
        expect(TICKER_BADGE_LABELS_EN).toEqual({ portfolio: 'In portfolio', watchlist: 'On watchlist' });
    });
});

describe('sumCashByCurrency', () => {
    it('suma los valores numericos y descarta lo no finito', () => {
        expect(sumCashByCurrency({ EUR: 100.5, USD: 50 })).toBeCloseTo(150.5, 10);
        expect(sumCashByCurrency({ EUR: 10, X: Number.NaN, Y: Number.POSITIVE_INFINITY })).toBe(10);
    });

    it('sin caja (null/undefined/no objeto) el importe es 0', () => {
        expect(sumCashByCurrency(null)).toBe(0);
        expect(sumCashByCurrency(undefined)).toBe(0);
        expect(sumCashByCurrency({})).toBe(0);
    });
});

describe('isBlankPortfolio', () => {
    it('blank solo sin posiciones, sin valor y sin caja', () => {
        expect(isBlankPortfolio({ holdings: [], totalValue: 0 })).toBe(true);
        expect(isBlankPortfolio({ holdings: [], totalValue: 0, cash: 0, equityValue: 0 })).toBe(true);
        expect(isBlankPortfolio({ holdings: [], totalValue: 0, cash: 10 })).toBe(false);
        expect(isBlankPortfolio({ holdings: [{}], totalValue: 0 })).toBe(false);
        expect(isBlankPortfolio({ holdings: [], totalValue: 5 })).toBe(false);
        expect(isBlankPortfolio({ holdings: [], totalValue: 0, equityValue: 1 })).toBe(false);
    });
});

describe('windowNav', () => {
    const dates = ['2025-12-30', '2025-12-31', '2026-01-01', '2026-01-02'];

    it('serie vacia devuelve vacio', () => {
        expect(windowNav([], [], '1M')).toEqual([]);
    });

    it('Todo devuelve todos los puntos con NAV, omitiendo los null', () => {
        expect(windowNav(dates, [1, null, 3, 4], 'Todo')).toEqual([
            { date: '2025-12-30', value: 1 },
            { date: '2026-01-01', value: 3 },
            { date: '2026-01-02', value: 4 },
        ]);
    });

    it('1S recorta por fechas de calendario contando el ultimo dia', () => {
        // 02-ene menos 7 dias: entran desde el 27-dic; los 4 puntos entran.
        expect(windowNav(dates, [1, 2, 3, 4], '1S')).toHaveLength(4);
        // Con ultima fecha 01-ene: 7 dias atras llega al 26-dic... 30-dic dentro; fuera nada.
        // Caso con hueco: un punto del 20-dic queda fuera de la ventana 1S.
        const d2 = ['2025-12-20', '2025-12-31', '2026-01-01', '2026-01-02'];
        expect(windowNav(d2, [9, 2, 3, 4], '1S')).toEqual([
            { date: '2025-12-31', value: 2 },
            { date: '2026-01-01', value: 3 },
            { date: '2026-01-02', value: 4 },
        ]);
    });

    it('YTD solo pinta el ano de la ultima fecha', () => {
        expect(windowNav(dates, [1, 2, 3, 4], 'YTD')).toEqual([
            { date: '2026-01-01', value: 3 },
            { date: '2026-01-02', value: 4 },
        ]);
    });

    it('periodo desconocido cae en la ventana por defecto de 30 dias', () => {
        const d2 = ['2025-11-01', '2026-01-01', '2026-01-02'];
        expect(windowNav(d2, [1, 2, 3], 'LOQUESEA')).toEqual([
            { date: '2026-01-01', value: 2 },
            { date: '2026-01-02', value: 3 },
        ]);
    });

    it('un punto sin NAV dentro de la ventana se omite, nunca se dibuja como 0', () => {
        const out = windowNav(dates, [1, 2, null, 4], '1M');
        expect(out.map((p) => p.date)).toEqual(['2025-12-30', '2025-12-31', '2026-01-02']);
    });
});
