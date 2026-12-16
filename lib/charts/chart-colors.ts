'use client';

import { useEffect, useMemo, useState } from 'react';

/**
 * Frontera de color de graficos (UI-14): los tokens --color-chart-* viven en
 * globals.css. Los atributos de presentacion SVG SI resuelven var() (probado
 * en Chrome sobre rect/text/stop, 16-dic-2026); el caso concreto que exige
 * resolver en JS es el BORDE DE CANVAS: lightweight-charts 5.3.0 solo parsea
 * rgb()/rgba() con comas en mezcla/contraste, asi que el canvas recibe el
 * computado concreto. El mismo computado da ademas los colores de sistema
 * (CanvasText/Canvas/GrayText) ya resueltos en forced-colors, y se relee al
 * cambiar data-contrast, prefers-contrast o forced-colors sin recrear el
 * grafico ni perder rango/seleccion. En SVG los componentes pueden usar el
 * valor resuelto o var() indistintamente; aqui usan el resuelto para que
 * HTML (leyendas) y canvas compartan una sola fuente.
 *
 * Los hex de FALLBACK son la unica tabla permitida (SSR / primer paint sin
 * CSS): deben coincidir con los valores base de los tokens en globals.css.
 */

const FALLBACK = {
    balanceUp: '#14b8a6',
    balanceDown: '#ef4444',
    balanceFlat: '#a1a1aa',
    axis: '#a1a1aa',
    grid: '#374151',
    tooltipBg: '#111827',
    tooltipInk: '#f3f4f6',
    gap: '#9ca3af',
    pointOutline: '#111111',
    series1: '#2dd4bf',
    price: '#60a5fa',
    candleUp: '#2dd4bf',
    candleDown: '#f87171',
    volumeSpike: '#fb7185',
    averageCost: '#93c5fd',
    target: '#a78bfa',
    fairValue: '#2dd4bf',
    support: '#94a3b8',
    resistance: '#fda4af',
    level: '#c4b5fd',
    axisLabelInk: '#101010',
    crosshairLabel: '#3f3f46',
    paneSeparator: '#27272a',
    upside: '#22c55e',
    downside: '#ef4444',
    eventThesis: '#2dd4bf',
    eventDecision: '#e879f9',
    eventResults: '#60a5fa',
    eventExDividend: '#34d399',
    eventFiling: '#a78bfa',
    eventInsider: '#fb923c',
    eventNews: '#f472b6',
    eventMovement: '#f87171',
    eventMixed: '#e5e7eb',
} as const;

export type ChartColors = { -readonly [K in keyof typeof FALLBACK]: string };
export type ChartColorKey = keyof ChartColors;

const VARS: { [K in keyof typeof FALLBACK]: string } = {
    balanceUp: '--color-chart-balance-up',
    balanceDown: '--color-chart-balance-down',
    balanceFlat: '--color-chart-balance-flat',
    axis: '--color-chart-axis',
    grid: '--color-chart-grid',
    tooltipBg: '--color-chart-tooltip-bg',
    tooltipInk: '--color-chart-tooltip-ink',
    gap: '--color-chart-gap',
    pointOutline: '--color-chart-point-outline',
    series1: '--color-chart-series-1',
    price: '--color-chart-price',
    candleUp: '--color-chart-candle-up',
    candleDown: '--color-chart-candle-down',
    volumeSpike: '--color-chart-volume-spike',
    averageCost: '--color-chart-average-cost',
    target: '--color-chart-target',
    fairValue: '--color-chart-fair-value',
    support: '--color-chart-support',
    resistance: '--color-chart-resistance',
    level: '--color-chart-level',
    axisLabelInk: '--color-chart-axis-label-ink',
    crosshairLabel: '--color-chart-crosshair-label',
    paneSeparator: '--color-chart-pane-separator',
    upside: '--color-chart-upside',
    downside: '--color-chart-downside',
    eventThesis: '--color-chart-event-thesis',
    eventDecision: '--color-chart-event-decision',
    eventResults: '--color-chart-event-results',
    eventExDividend: '--color-chart-event-ex-dividend',
    eventFiling: '--color-chart-event-filing',
    eventInsider: '--color-chart-event-insider',
    eventNews: '--color-chart-event-news',
    eventMovement: '--color-chart-event-movement',
    eventMixed: '--color-chart-event-mixed',
};

let probe: HTMLDivElement | null = null;

export function readChartColors(): ChartColors {
    if (typeof document === 'undefined') return { ...FALLBACK };
    // El probe se crea perezoso AQUI (efecto/lectura post-mount), nunca en el
    // inicializador de render: el estado inicial es FALLBACK estable (SSR).
    if (!probe) {
        probe = document.createElement('div');
        probe.style.display = 'none';
        document.body.appendChild(probe);
    }
    const out = {} as ChartColors;
    for (const key of Object.keys(VARS) as (keyof typeof FALLBACK)[]) {
        probe.style.color = `var(${VARS[key]}, ${FALLBACK[key]})`;
        const resolved = getComputedStyle(probe).color.trim();
        out[key] = resolved || FALLBACK[key];
    }
    return out;
}

/** Colores resueltos, reactivos a data-contrast / prefers-contrast / forced-colors. */
/**
 * lightweight-charts 5.3.0 solo entiende rgb()/rgba() CON COMAS en sus rutas
 * de mezcla/contraste (ColorParser del paquete instalado): el computado del
 * navegador ya sale en esa forma, asi que aqui se normaliza y se conserva el
 * alfa. Cualquier otra forma (oklch, color(), var() cruda) no debe llegar.
 */
export function toSrgb(color: string): string {
    const trimmed = color.trim();
    if (trimmed === 'transparent') return trimmed;
    // El fallback de montaje es hex: convertirlo a rgb(), nunca a negro.
    const hex = trimmed.match(/^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i);
    if (hex) {
        const raw = hex[1].length <= 4
            ? [...hex[1]].map((c) => c + c).join('')
            : hex[1];
        const r = parseInt(raw.slice(0, 2), 16);
        const g = parseInt(raw.slice(2, 4), 16);
        const b = parseInt(raw.slice(4, 6), 16);
        const a = raw.length === 8 ? parseInt(raw.slice(6, 8), 16) / 255 : null;
        return a === null ? `rgb(${r}, ${g}, ${b})` : `rgba(${r}, ${g}, ${b}, ${Math.round(a * 1000) / 1000})`;
    }
    const match = trimmed.match(/^rgba?\(\s*(\d+(?:\.\d+)?)[,\s]+(\d+(?:\.\d+)?)[,\s]+(\d+(?:\.\d+)?)(?:[,/\s]+(\d*\.?\d+))?\)$/i);
    if (!match) return 'rgb(0, 0, 0)';
    const [, r, g, b, a] = match;
    // El parser de lightweight-charts solo acepta canales ENTEROS 0-255.
    const chan = (v: string) => Math.min(255, Math.max(0, Math.round(Number(v))));
    return a === undefined ? `rgb(${chan(r)}, ${chan(g)}, ${chan(b)})` : `rgba(${chan(r)}, ${chan(g)}, ${chan(b)}, ${Number(a)})`;
}

/** Aplica un alfa extra sobre un color sRGB ya resuelto, conservando el previo. */
export function withAlpha(color: string, alpha: number): string {
    const srgb = toSrgb(color);
    const match = srgb.match(/^rgba?\((\d+), (\d+), (\d+)(?:, (\d*\.?\d+))?\)$/);
    if (!match) return srgb;
    const [, r, g, b, a] = match;
    // Alfa compuesto con precision; canales ya enteros (ver toSrgb).
    return `rgba(${r}, ${g}, ${b}, ${Math.round(Math.min(1, Math.max(0, Number(a ?? '1') * alpha)) * 1000) / 1000})`;
}

export function useChartColors(): ChartColors {
    // Estado inicial SSR estable: nada de DOM en el inicializador de render.
    const [colors, setColors] = useState<ChartColors>(FALLBACK);
    useEffect(() => {
        const update = () => {
            // Leer/probar el DOM ANTES del setter: React puede ejecutar un
            // updater funcional durante el render; efectos solo aqui fuera.
            const next = readChartColors();
            setColors((previous) =>
                // Guard de identidad: mismo tema, mismo objeto (no re-render).
                (Object.keys(next) as (keyof ChartColors)[]).every((key) => next[key] === previous[key]) ? previous : next);
        };
        update();
        const observer = new MutationObserver(update);
        observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-contrast', 'class'] });
        // jsdom y navegadores antiguos no siempre tienen matchMedia: sin el
        // listener el valor sigue saliendo del primer calculo y del observer.
        const queries = typeof matchMedia === 'function'
            ? [matchMedia('(forced-colors: active)'), matchMedia('(prefers-contrast: more)')]
            : [];
        queries.forEach((query) => query.addEventListener('change', update));
        return () => {
            observer.disconnect();
            queries.forEach((query) => query.removeEventListener('change', update));
        };
    }, []);
    return colors;
}

/** forced-colors activo y reactivo (velas huecas/llenas, volumen destacado). */
export function useForcedColors(): boolean {
    const [forced, setForced] = useState(false);
    useEffect(() => {
        if (typeof matchMedia !== 'function') return;
        const query = matchMedia('(forced-colors: active)');
        const update = () => setForced(query.matches);
        update();
        query.addEventListener('change', update);
        return () => query.removeEventListener('change', update);
    }, []);
    return forced;
}

/** Misma fuente, serializada rgb()/rgba() con comas para el borde de canvas. */
export function useChartCanvasColors(): ChartColors {
    const colors = useChartColors();
    // Memo por identidad de colors: sin cambio de tema el objeto es el MISMO
    // y los efectos del grafico no se reejecutan en cada render del cursor.
    return useMemo(() => {
        const out = {} as ChartColors;
        for (const key of Object.keys(colors) as (keyof ChartColors)[]) out[key] = toSrgb(colors[key]);
        return out;
    }, [colors]);
}
