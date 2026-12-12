import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import manifest from '@/app/manifest';
import { APPLE_SPLASH_IMAGES } from '@/lib/pwa/apple-splash';

// Instalabilidad (Chrome/Android): nombre, start_url, display standalone e iconos 192 y 512.
// Maskable: iconos propios para que Android recorte sin bordes blancos.
const m = manifest();
const pub = (src: string) => path.join(process.cwd(), 'public', src);

/** Ancho y alto del PNG leídos de la cabecera IHDR (bytes 16-23). */
function pngSize(file: string): { w: number; h: number } {
    const b = readFileSync(file);
    expect(b.subarray(1, 4).toString('ascii')).toBe('PNG');
    return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}

describe('manifest de la PWA', () => {
    it('es instalable: standalone, español, alcance y arranque en la raíz', () => {
        expect(m.display).toBe('standalone');
        expect(m.lang).toBe('es');
        expect(m.start_url).toBe('/');
        expect(m.scope).toBe('/');
        expect(m.id).toBe('/');
        expect(m.name).toBeTruthy();
        expect(m.short_name).toBe('GerarAI');
        expect((m.short_name ?? '').length).toBeLessThanOrEqual(12);
        expect(m.orientation).toBe('portrait');
    });

    it('theme_color y background_color son la única oscura y coinciden con el viewport y el body', () => {
        const layout = readFileSync('app/layout.tsx', 'utf8');
        const theme = /themeColor:\s*'(#[0-9a-fA-F]{6})'/.exec(layout)?.[1];
        expect(theme).toBeDefined();
        expect(m.theme_color?.toLowerCase()).toBe(theme!.toLowerCase());
        expect(m.background_color?.toLowerCase()).toBe(theme!.toLowerCase());
        expect(layout).toMatch(/colorScheme:\s*'dark'/);
    });

    it('declara iconos 192 y 512 (any) y 192 y 512 (maskable), y cada uno existe con su tamaño real', () => {
        const icons = m.icons ?? [];
        const key = (i: { sizes?: string; purpose?: string }) => `${i.sizes}/${i.purpose}`;
        expect(icons.map(key).sort()).toEqual(['192x192/any', '192x192/maskable', '512x512/any', '512x512/maskable']);
        for (const icon of icons) {
            expect(icon.type).toBe('image/png');
            expect(icon.src.startsWith('/assets/icons/')).toBe(true);
            const file = pub(icon.src);
            expect(existsSync(file), icon.src).toBe(true);
            const [w, h] = (icon.sizes as string).split('x').map(Number);
            expect(pngSize(file), icon.src).toEqual({ w, h });
        }
    });

    it('los maskable son archivos distintos de los any', () => {
        const byPurpose = (p: string) => (m.icons ?? []).filter((i) => i.purpose === p).map((i) => i.src);
        for (const src of byPurpose('maskable')) expect(byPurpose('any')).not.toContain(src);
    });

    it('las capturas son reales: narrow y wide, ficheros existentes con su tamaño exacto', () => {
        const shots = (m.screenshots ?? []) as { src: string; sizes: string; type?: string; form_factor?: string }[];
        expect(shots.map((s) => s.form_factor).sort()).toEqual(['narrow', 'wide']);
        for (const shot of shots) {
            expect(shot.type).toBe('image/png');
            // Nunca el icono reciclado como captura (el error que había antes).
            expect(shot.src).not.toContain('/assets/icons/');
            const file = pub(shot.src);
            expect(existsSync(file), shot.src).toBe(true);
            const [w, h] = shot.sizes.split('x').map(Number);
            expect(pngSize(file), shot.src).toEqual({ w, h });
        }
    });

    it('el icono de iPhone (apple-touch) existe, es 180x180 y el layout lo enlaza', () => {
        expect(pngSize(pub('/assets/icons/apple-touch-icon.png'))).toEqual({ w: 180, h: 180 });
        const layout = readFileSync('app/layout.tsx', 'utf8');
        expect(layout).toContain("url: '/assets/icons/apple-touch-icon.png'");
        expect(layout).toMatch(/appleWebApp:\s*\{\s*capable:\s*true/);
    });

    it('accesos directos del icono: rutas reales dentro del alcance, con icono existente', () => {
        const shortcuts = m.shortcuts ?? [];
        expect(shortcuts.map((sc) => sc.url)).toEqual(['/portfolio', '/alerts', '/search']);
        for (const sc of shortcuts) {
            expect(sc.name).toBeTruthy();
            expect(sc.url.startsWith(m.scope ?? '/')).toBe(true);
            // La ruta existe en el App Router (grupo (root) no forma parte de la URL).
            expect(existsSync(path.join(process.cwd(), 'app', '(root)', sc.url, 'page.tsx')), sc.url).toBe(true);
            for (const icon of sc.icons ?? []) {
                expect(existsSync(pub(icon.src)), icon.src).toBe(true);
            }
        }
        expect(m.launch_handler).toEqual({ client_mode: 'navigate-existing' });
    });

    it('splash de iOS: cada entrada tiene PNG real a su tamaño y el layout lo declara', () => {
        expect(APPLE_SPLASH_IMAGES.length).toBeGreaterThanOrEqual(8);
        const seen = new Set<string>();
        for (const img of APPLE_SPLASH_IMAGES) {
            expect(seen.has(img.media), img.media).toBe(false);
            seen.add(img.media);
            expect(img.media).toContain('orientation: portrait');
            const file = pub(img.url);
            expect(existsSync(file), img.url).toBe(true);
            expect(pngSize(file), img.url).toEqual({ w: img.width, h: img.height });
        }
        const layout = readFileSync('app/layout.tsx', 'utf8');
        expect(layout).toContain('startupImage: APPLE_SPLASH_IMAGES');
    });
});
