import { describe, expect, it } from 'vitest';

import {
    DEFAULT_HOME_LAYOUT,
    HOME_BLOCKS,
    homePresetLayout,
    isDefaultHomeLayout,
    moveHomeBlock,
    isHomeBlockHalfWidth,
    parseHomeLayout,
    serializeHomeLayout,
    toggleHomeBlock,
    toggleHomeBlockWidth,
    visibleHomeBlocks,
} from '@/lib/home/home-layout';

describe('home-layout', () => {
    it('sin preferencia guardada, Inicio es la vista mínima enfocada (sin duplicar Cartera)', () => {
        expect(DEFAULT_HOME_LAYOUT.view).toBe('minima');
        expect(visibleHomeBlocks(DEFAULT_HOME_LAYOUT)).toEqual(['today', 'portfolio', 'alerts']);
        expect(isDefaultHomeLayout(DEFAULT_HOME_LAYOUT)).toBe(true);
        expect(parseHomeLayout(null)).toBeNull();
        expect(parseHomeLayout(undefined)).toBeNull();
    });

    it('la spec persiste y se relee igual (vista, orden y ocultos)', () => {
        for (const view of ['completa', 'cartera', 'mercado', 'decisiones', 'minima'] as const) {
            const layout = homePresetLayout(view);
            const spec = serializeHomeLayout(layout);
            expect(spec.length).toBeLessThanOrEqual(64);
            expect(parseHomeLayout(spec)).toEqual(layout);
        }
        const custom = moveHomeBlock(toggleHomeBlock(homePresetLayout('completa'), 'news'), 'watchlist', -1);
        expect(custom.view).toBe('personalizada');
        expect(parseHomeLayout(serializeHomeLayout(custom))).toEqual(custom);
    });

    it('las vistas preset ocultan y reordenan de verdad', () => {
        expect(visibleHomeBlocks(homePresetLayout('minima'))).toEqual(['today', 'portfolio', 'alerts']);
        expect(visibleHomeBlocks(homePresetLayout('cartera'))).not.toContain('market');
        expect(visibleHomeBlocks(homePresetLayout('mercado'))[1]).toBe('market');
        expect(visibleHomeBlocks(homePresetLayout('completa'))).toEqual([...HOME_BLOCKS]);
    });

    it('una spec ilegible o manipulada no se acepta como vista declarada', () => {
        expect(parseHomeLayout('v2:completa:tmp:')).toBeNull();
        expect(parseHomeLayout('v1:inventada:tmp:')).toBeNull();
        expect(parseHomeLayout('v1:completa:tmz:')).toBeNull();
        expect(parseHomeLayout('basura')).toBeNull();
        expect(parseHomeLayout(42)).toBeNull();
        // Declara «completa» pero oculta noticias: manda el contenido.
        const manipulated = parseHomeLayout('v1:completa:tmpsalcwon:n');
        expect(manipulated?.view).toBe('personalizada');
        expect(manipulated?.hidden).toEqual(['news']);
    });

    it('los bloques añadidos tras guardar la preferencia nacen visibles al final', () => {
        // Spec antigua sin «news» (n) en el orden.
        const layout = parseHomeLayout('v1:personalizada:pt:');
        expect(layout?.order[0]).toBe('portfolio');
        expect(layout?.order).toContain('news');
        expect(visibleHomeBlocks(layout!)).toContain('news');
        expect(layout?.order).toHaveLength(HOME_BLOCKS.length);
    });

    it('ocultar el último bloque visible no deja un Inicio vacío', () => {
        let layout = homePresetLayout('minima');
        layout = toggleHomeBlock(layout, 'today');
        layout = toggleHomeBlock(layout, 'portfolio');
        expect(visibleHomeBlocks(layout)).toEqual(['alerts']);
        expect(toggleHomeBlock(layout, 'alerts')).toEqual(layout);
    });

    it('mover en el borde no cambia nada y volver al preset lo reconoce', () => {
        expect(moveHomeBlock(DEFAULT_HOME_LAYOUT, 'today', -1)).toEqual(DEFAULT_HOME_LAYOUT);
        expect(moveHomeBlock(DEFAULT_HOME_LAYOUT, 'onboarding', 1)).toEqual(DEFAULT_HOME_LAYOUT);
        const moved = moveHomeBlock(DEFAULT_HOME_LAYOUT, 'portfolio', -1);
        expect(moved.view).toBe('personalizada');
        const back = moveHomeBlock(moved, 'portfolio', 1);
        expect(back.view).toBe('minima');
        expect(isDefaultHomeLayout(back)).toBe(true);
    });
});


it('prioriza decisiones pendientes sin añadir ruido de mercado', () => {
    const visible = visibleHomeBlocks(homePresetLayout('decisiones'));
    expect(visible.slice(0, 5)).toEqual(['today', 'attention', 'alerts', 'calendar', 'opportunities']);
    expect(visible).not.toContain('market');
    expect(visible).toContain('portfolio');
});

it('mover salta los bloques ocultos: un puesto visible, no un intercambio invisible', () => {
    // Decisiones oculta market/news/onboarding: subir «portfolio» debe
    // pasar por delante del siguiente VISIBLE, no intercambiarse con un
    // oculto sin que nada cambie en pantalla.
    const decisiones = homePresetLayout('decisiones');
    const before = visibleHomeBlocks(decisiones);
    const moved = moveHomeBlock(decisiones, 'portfolio', -1);
    const after = visibleHomeBlocks(moved);
    expect(after.indexOf('portfolio')).toBe(before.indexOf('portfolio') - 1);
    expect(after).not.toEqual(before);
    // Y bajar desde el primer visible tampoco se pierde entre ocultos.
    const down = moveHomeBlock(decisiones, 'today', 1);
    expect(visibleHomeBlocks(down)[0]).toBe('attention');
});

describe('home-layout: widgets a media anchura', () => {
    it('sin medias anchuras la spec es la de siempre y las antiguas se releen', () => {
        const spec = serializeHomeLayout(homePresetLayout('minima'));
        expect(spec.split(':')).toHaveLength(4);
        expect(parseHomeLayout(spec)?.half).toEqual([]);
        expect(parseHomeLayout('v1:personalizada:pt:')?.half).toEqual([]);
    });

    it('la media anchura persiste en el quinto segmento y personaliza la vista', () => {
        const layout = toggleHomeBlockWidth(homePresetLayout('minima'), 'portfolio');
        expect(layout.view).toBe('personalizada');
        expect(isHomeBlockHalfWidth(layout, 'portfolio')).toBe(true);
        const spec = serializeHomeLayout(layout);
        expect(spec.split(':')).toHaveLength(5);
        expect(spec.length).toBeLessThanOrEqual(64);
        expect(parseHomeLayout(spec)).toEqual(layout);
        const back = toggleHomeBlockWidth(layout, 'portfolio');
        expect(back.view).toBe('minima');
        expect(serializeHomeLayout(back).split(':')).toHaveLength(4);
    });

    it('mover u ocultar no pierde la anchura elegida', () => {
        let layout = toggleHomeBlockWidth(homePresetLayout('completa'), 'news');
        layout = moveHomeBlock(layout, 'news', -1);
        layout = toggleHomeBlock(layout, 'market');
        expect(isHomeBlockHalfWidth(layout, 'news')).toBe(true);
        expect(parseHomeLayout(serializeHomeLayout(layout))).toEqual(layout);
    });

    it('un código de anchura inventado invalida la spec entera', () => {
        expect(parseHomeLayout('v1:personalizada:tmpsalcwon::z')).toBeNull();
    });
});
