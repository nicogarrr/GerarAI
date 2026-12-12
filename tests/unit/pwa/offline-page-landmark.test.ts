import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// La página sintética «Sin conexión» del service worker dejaba el h1 y el texto
// en un <div> suelto, fuera de cualquier landmark (axe «region»; apareció en el
// barrido móvil de /knowledge-graph y de las vistas de la ficha cuando la red
// cayó a mitad de carga). Además era solo en español: la app es es/en y el
// aviso debe seguir el Accept-Language de la navegación.
function offlineHtml(lang: string): string {
    const src = fs.readFileSync(path.join(process.cwd(), 'public', 'sw.js'), 'utf8');
    const copy = src.match(/const OFFLINE_COPY = \{[\s\S]*?\n\};/);
    const fn = src.match(/function offlineHtml\(lang\) \{[\s\S]*?\n\}/);
    expect(copy).not.toBeNull();
    expect(fn).not.toBeNull();
    return new Function(`${copy![0]}\n${fn![0]}\nreturn offlineHtml(${JSON.stringify(lang)});`)() as string;
}

describe('service worker: página offline dentro de un landmark', () => {
    it('el titular y el mensaje viven dentro de <main> (es)', () => {
        const doc = new DOMParser().parseFromString(offlineHtml('es'), 'text/html');
        const h1 = doc.querySelector('h1');
        const p = doc.querySelector('p');
        expect(doc.documentElement.lang).toBe('es');
        expect(h1?.textContent).toBe('Sin conexión');
        expect(h1?.closest('main')).not.toBeNull();
        expect(p?.closest('main')).not.toBeNull();
        // Nada de contenido visible suelto en <body> fuera del landmark.
        const loose = Array.from(doc.body.children).filter((el) => el.tagName !== 'MAIN');
        expect(loose).toEqual([]);
    });

    it('en inglés cuando el navegador pide en, con lang correcto', () => {
        const doc = new DOMParser().parseFromString(offlineHtml('en'), 'text/html');
        expect(doc.documentElement.lang).toBe('en');
        expect(doc.querySelector('h1')?.textContent).toBe('You are offline');
        expect(doc.querySelector('button')?.textContent).toBe('Retry');
        expect(doc.querySelector('h1')?.closest('main')).not.toBeNull();
    });

    it('el botón de reintento tiene foco visible y la recarga al volver la red', () => {
        const html = offlineHtml('es');
        expect(html).toContain('button:focus-visible');
        expect(html).toContain('addEventListener("online"');
    });

    it('el idioma sale del Accept-Language, con español por defecto', () => {
        const src = fs.readFileSync(path.join(process.cwd(), 'public', 'sw.js'), 'utf8');
        expect(src).toContain("request.headers?.get?.('accept-language')");
        expect(src).toContain('offlineHtml(offlineLang(request))');
    });
});
