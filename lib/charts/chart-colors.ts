'use client';

import { useEffect, useState } from 'react';

/**
 * Frontera de color de graficos SVG (UI-14): los tokens --color-chart-* viven
 * en globals.css; los atributos de presentacion SVG (fill/stroke/stopColor)
 * NO resuelven var(), asi que aqui se leen ya computados (incluidos los
 * colores de sistema CanvasText/Canvas/GrayText en forced-colors, que salen
 * como rgb concreto) y se releen al cambiar data-contrast, prefers-contrast
 * o forced-colors, sin recrear el grafico ni perder rango/seleccion.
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
} as const;

export type ChartColors = { -readonly [K in keyof typeof FALLBACK]: string };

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
};

let probe: HTMLDivElement | null = null;

export function readChartColors(): ChartColors {
    if (typeof document === 'undefined') return { ...FALLBACK };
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
export function useChartColors(): ChartColors {
    const [colors, setColors] = useState<ChartColors>(() => readChartColors());
    useEffect(() => {
        const update = () => setColors(readChartColors());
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
