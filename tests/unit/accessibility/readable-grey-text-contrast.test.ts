import { readFileSync } from 'node:fs';

import { createElement } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';
import { LIVE_QUOTE_GROUPS, type LiveMarketsResult, type LiveQuote } from '@/lib/market/live-quotes';

import { contrastRatio } from './contrast-helpers';
import { checkLegible, explicitBaseColor, explicitSizePx, themeTokens } from './legible-text-guard';

// Determinista: el grupo inicial queda en vuelo (sin banner de error; la
// tabla pinta desde initial) y la pestaña bajo demanda rechaza (estado
// vacío). Un vi.fn() pelado rechazaba AMBAS y el banner tapaba la tabla
// segun la carrera (rojo intermitente, sobre todo en la variante en).
vi.mock('@/lib/actions/live-quotes.actions', () => ({
    getLiveMarketGroup: vi.fn((kind: string) => kind === 'indice'
        ? new Promise(() => {})
        : Promise.reject(new Error('live_quotes_unavailable'))),
}));

// Texto de lectura en temas, cuellos, macro-calendar, LiveMarketsPanel,
// SignInForm y ManualDemoPanel, y ticks de ShareCapitalChart. Auditoría de
// contraste (11 nov) rehecha tras el NO FAV: los grises de esta app NO son
// los de Tailwind — app/globals.css los redefine (gray-500=#a1a1aa,
// gray-400=#d4d4d8) — y todo ratio se mide con los tokens parseados del CSS
// real (ver legible-text-guard.ts).
//
// Con tokens reales, gray-500 mide 6.91-7.72:1 sobre surface-0/1 y gray-800:
// ya cumplía AA. Lo que NO cumplía y se corrige aquí:
//   - texto a 10-11 px en los elementos auditados (temas badge y razón,
//     cuellos badge y meta) -> se sube a text-xs (12px).
// Los ticks de PortfolioNavChart (#6b7280 duro, 3.94:1 sobre surface-1) los
// cubre la PR del agente de cartera; los de ShareCapitalChart ya son #9ca3af.

function classTokens(className: string): string[] {
    return className.split(/\s+/).filter(Boolean);
}

/** className de la línea con el ancla (o hasta `back` líneas antes, para JSX multilínea). */
function classNamesWith(src: string, anchor: RegExp, back = 0): string[][] {
    const lines = src.split('\n');
    return lines
        .flatMap((line, i) => (anchor.test(line) ? lines.slice(Math.max(0, i - back), i + 1) : []))
        .flatMap((line) => [...line.matchAll(/className="([^"]*)"/g)].map((m) => classTokens(m[1])));
}

function expectLegible(tokens: string[][], bg: string, what: string): void {
    expect(tokens.length, `no se encuentra ${what}`).toBeGreaterThan(0);
    for (const t of tokens) {
        const check = checkLegible(t, bg);
        expect(check.ok, `${what}: ${check.reason ?? ''}`).toBe(true);
    }
}

describe('texto de lectura en temas/cuellos/macro/mercados/auth/paper-trading', () => {
    it('los tokens del tema se parsean del CSS real (no hardcodes de Tailwind)', () => {
        const css = themeTokens();
        expect(css['gray-500']).toBe('#a1a1aa');
        expect(css['gray-400']).toBe('#d4d4d8');
        expect(css['surface-0']).toBe('#0a0a0b');
        expect(css['gray-800']).toBe('#18181b');
    });

    it('temas: el rank, la razón del ticker y el badge son legibles', () => {
        const src = readFileSync('app/(root)/temas/page.tsx', 'utf8');
        expectLegible(classNamesWith(src, /\{rank === null/), 'surface-0', 'el rank del tema');
        expectLegible(classNamesWith(src, /themeReasonText\(row\.reason/, 1), 'surface-0', 'la razón del ticker');
        // El badge lleva color dinámico por kind dentro de un template
        // literal: tamaño explícito >= 12px (su contraste, medido abajo, cumple).
        const badgeTpl = src.match(/className=\{`([^`]*font-bold uppercase[^`]*)`\}/);
        expect(badgeTpl, 'no se encuentra el badge del tema').not.toBeNull();
        const badgeTokens = classTokens(badgeTpl![1].replace(/\$\{[^}]*\}/g, ' '));
        expect(explicitSizePx(badgeTokens), 'el badge del tema no puede bajar de 12px').toBeGreaterThanOrEqual(12);
    });

    it('cuellos: el badge N/D y la meta de descubrimiento son legibles', () => {
        const src = readFileSync('app/(root)/cuellos/page.tsx', 'utf8');
        // #6289 rediseñó el badge N/D (píldora con bg-surface-2, mismo #18181b que
        // gray-800); se mide contra ese fondo, con los mismos tokens reales.
        expectLegible(classNamesWith(src, /bg-surface-2 px-2\.5 py-0\.5/), 'surface-2', 'el badge N/D');
        expectLegible(classNamesWith(src, /discoveryMeta/, 1), 'surface-0', 'la meta de descubrimiento');
    });

    it('macro-calendar: la fecha de presentación es legible', () => {
        const src = readFileSync('app/(root)/macro-calendar/page.tsx', 'utf8');
        expectLegible(classNamesWith(src, /entry\.filed_at/), 'surface-0', 'la fecha de presentación');
    });

    // La hora hereda el estilo de su línea y la ayuda se abre en un portal.
    // Comprobar el texto que se lee, no la posición del ternario en el JSX.
    it.each(['es', 'en'] as const)('LiveMarketsPanel: cotizaciones, ayuda, vacío y pie son legibles (%s)', async (locale) => {
        // El caso anterior deja location.hash en otra pestaña y el panel la
        // reabre por deep-link: cada variante empieza sin hash (rojo en cadena).
        window.history.replaceState(null, '', window.location.pathname);
        const ti = createTranslator(locale);
        const { specs } = LIVE_QUOTE_GROUPS[0];
        const fetchedAt = Date.UTC(2026, 10, 13, 15);
        const quote: LiveQuote = {
            ...specs[0], price: 16000, change: 10, changePercent: 0.17, timestamp: fetchedAt / 1000,
            currency: 'USD', session: 'regular', exchangeName: 'TEST-MIC', instrumentType: 'INDEX',
        };
        // fetchedAt FRESCO (ahora): el panel no refetcha el grupo al montar y
        // el mock sin implementacion (rechaza) solo ejercita el vacio de la
        // pestaña bajo demanda. La fila conserva su timestamp fijo de las 16:00.
        const initial: LiveMarketsResult = {
            fetchedAt: Date.now(),
            groups: [{ key: 'indice', quotes: [quote, { ...quote, ...specs[1], timestamp: null, exchangeName: null }, null] }],
        };
        render(createElement(LiveMarketsPanel, { initial }), {
            wrapper: (props) => createElement(LocaleProvider, { locale, ...props }),
        });

        function readable(element: HTMLElement, what: string, bg = 'surface-0') {
            const ink = element.closest<HTMLElement>('[class*="text-"]');
            expect(ink, what).not.toBeNull();
            expectLegible([[...ink!.classList]], bg, what);
        }

        // El primer render puede estar en «Loading...» (diccionario/en suspenso):
        // esperar a que pinte el contenido, no asumir render síncrono.
        readable(await screen.findByText(specs[2].symbol), 'el símbolo sin cotización');
        readable(screen.getByText(/TEST-MIC/), 'la línea de identidad');
        // El <time> rotula el dia junto a la hora (contrato accesible vigente);
        // la cabecera repite la hora, asi que se elige el elemento <time>.
        const time = screen.getAllByText(/16:00:00/).find((el) => el.tagName === 'TIME')!;
        expect(time).not.toBeUndefined();
        expect(time).toHaveAttribute('datetime', new Date(fetchedAt).toISOString());
        readable(time, 'la hora de la cotización');
        readable(screen.getByText(ti('markets.live.noTime')), 'la hora desconocida');
        readable(screen.getByRole('status'), 'la cabecera de actualización');

        const label = `${ti('ui.infoTip')}: ${ti('markets.live.tabs.indice')}`;
        const info = screen.getByRole('button', { name: label });
        fireEvent.click(info);
        const dialog = await screen.findByRole('dialog', { name: label });
        expect(dialog).toHaveClass('bg-gray-900');
        readable(within(dialog).getByText(ti('markets.live.notes.indice')), 'la nota de la pestaña', 'gray-900');
        readable(within(dialog).getByText(ti('markets.live.footer')), 'el pie del panel tras la (i)', 'gray-900');
        fireEvent.click(info);

        fireEvent.mouseDown(screen.getByRole('tab', { name: ti('markets.live.tabs.accion') }));
        // La pestaña se pide bajo demanda: el vacío aparece tras el intento
        // fallido de carga, no en el primer render.
        readable(await screen.findByText(ti('markets.live.groupEmpty')), 'el estado vacío de grupo');
    });

    it('SignInForm: el subtítulo 2FA y el botón de volver son legibles', () => {
        const src = readFileSync('components/forms/SignInForm.tsx', 'utf8');
        expectLegible(classNamesWith(src, /auth\.twoFactor\.subtitle/, 1), 'surface-0', 'el subtítulo de 2FA');
        expectLegible(classNamesWith(src, /w-full text-center text-sm/), 'surface-0', 'el botón de volver');
    });

    it('ManualDemoPanel: nota de valoración y valoración obsoleta son legibles', () => {
        const src = readFileSync('components/paper-trading/ManualDemoPanel.tsx', 'utf8');
        expectLegible(classNamesWith(src, /paperTrading\.valuation\.note/, 1), 'surface-1', 'la nota de valoración');
        expectLegible(classNamesWith(src, /valuation\.(stale|unavailable)/, 2), 'surface-1', 'la valoración obsoleta o no disponible');
    });

    it('ShareCapitalChart: los ticks usan el token chart-axis y mide >= 4.5:1', () => {
        const src = readFileSync('components/research/ShareCapitalChart.tsx', 'utf8');
        const uses = [...src.matchAll(/tick=\{\{[^}]*fill: chartColors\.axis/g)];
        expect(uses.length, 'los ticks deben salir del token chart-axis (UI-14)').toBeGreaterThan(0);
        expect(src, 'sin hex suelto en los ticks').not.toMatch(/tick=\{\{[^}]*fill: '#/);
        // Valor base del token en globals.css contra surface-1 real; el
        // levantamiento a #d4d4d8 en mas contraste solo lo mejora.
        const globals = readFileSync('app/globals.css', 'utf8');
        const axis = globals.match(/--color-chart-axis: (#[0-9a-f]{6});/);
        expect(axis, 'token --color-chart-axis definido en globals.css').not.toBeNull();
        const css = themeTokens();
        expect(contrastRatio(axis![1], css['surface-1']), 'chart-axis bajo AA sobre surface-1').toBeGreaterThanOrEqual(4.5);
    });

    it('mutantes: el guard real rechaza gray-600, gray-500/80, sin color base y <12px', () => {
        // Invoca el guard real (checkLegible), no una copia.
        expect(checkLegible(['text-xs', 'text-gray-600'], 'surface-0').ok, 'gray-600 (1.89:1) debe fallar').toBe(false);
        expect(checkLegible(['text-xs', 'text-gray-500/80'], 'surface-0').ok, 'gray-500/80 (sin base plena) debe fallar').toBe(false);
        expect(checkLegible(['text-xs'], 'surface-0').ok, 'sin color base debe fallar').toBe(false);
        expect(checkLegible(['text-[11px]', 'text-gray-400'], 'surface-0').ok, '11px debe fallar').toBe(false);
        expect(checkLegible(['text-[10px]', 'text-gray-400'], 'surface-0').ok, '10px debe fallar').toBe(false);
        expect(checkLegible(['text-gray-400'], 'surface-0').ok, 'sin tamaño explícito debe fallar').toBe(false);
        expect(checkLegible(['text-xs', 'text-nonexistent-500'], 'surface-0').ok, 'token desconocido debe fallar cerrado').toBe(false);
        // Y acepta lo que de verdad cumple (medido: gray-500 real = 7.72:1, gray-400 real = 13.39:1 sobre surface-0):
        expect(checkLegible(['text-xs', 'text-gray-500'], 'surface-0').ok).toBe(true);
        expect(checkLegible(['text-xs', 'text-gray-400'], 'surface-0').ok).toBe(true);
        // text-center u otras utilidades text-* no color no estorban:
        expect(explicitBaseColor(classTokens('py-6 text-center text-sm text-gray-500'))).toBe('gray-500');
    });
});
