'use client';

import { useEffect, useMemo, useState } from 'react';

import { FALLBACK, VARS, chartColorVar, type ChartColors, type ChartColorKey } from './chart-tokens';

export { FALLBACK, VARS, chartColorVar, type ChartColors, type ChartColorKey };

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
