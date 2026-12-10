/**
 * Lote 20 de cobertura frontend: lib/logos/site-icon ya tenia 91 % (149/164,
 * medido por el auditor FAV con sus 61 tests); este lote pinea las capas
 * anti-SSRF nuevas que esa suite no cubria. Anti-SSRF en dos capas,
 * iconos de la web oficial de la empresa con fetch y DNS inyectables. Cada
 * test pinea un limite duro del modulo.
 */
import { describe, expect, it, vi } from 'vitest';

import {
    domainFromWebsite, fetchSiteIcon, iconCandidatesFromHtml, imageSide, isSafeIconUrl,
} from '@/lib/logos/site-icon';

const publicLookup = async (host: string) => [{ address: '93.184.216.34', family: 4 }];
const privateLookup = async () => [{ address: '192.168.0.1', family: 4 }];

const png = (w: number, h: number, pad = 200) => {
    const b = new Uint8Array(pad);
    b[0] = 0x89; b[1] = 0x50; b[2] = 0x4e; b[3] = 0x47;
    b[16] = (w >> 24) & 255; b[17] = (w >> 16) & 255; b[18] = (w >> 8) & 255; b[19] = w & 255;
    b[20] = (h >> 24) & 255; b[21] = (h >> 16) & 255; b[22] = (h >> 8) & 255; b[23] = h & 255;
    return b;
};
const res = (body: BodyInit | null, init: ResponseInit = {}) =>
    new Response(body, { status: 200, ...init });

describe('isSafeIconUrl: solo https, hosts con nombre, sin IPs ni credenciales', () => {
    it('acepta https con nombre de dominio; rechaza todo lo demas', () => {
        expect(isSafeIconUrl('https://www.apple.com/favicon.ico')).toBe(true);
        expect(isSafeIconUrl('https://apple.com:443/x.png')).toBe(true);
        for (const bad of ['http://apple.com/x.png', 'https://user:pw@apple.com/x.png',
            'https://apple.com:8080/x.png', 'https://127.0.0.1/x.png', 'https://[::1]/x.png',
            'https://localhost/x.png', 'https://foo.local/x.png', 'https://foo.internal/x.png',
            'https://sinpuntos/x.png', 'no-es-url']) {
            expect(isSafeIconUrl(bad)).toBe(false);
        }
    });
});

describe('iconCandidatesFromHtml: los <link> de la portada, mejor primero', () => {
    it('apple-touch-icon gana a icon; mask-icon no cuenta; hrefs relativos se resuelven', () => {
        const html = `<html><head>
            <link rel="mask-icon" href="/mask.svg" color="#000">
            <link rel="icon" href="/favicon-16x16.png" sizes="16x16">
            <link rel="apple-touch-icon" href="/apple.png">
            <link rel="shortcut icon" href="https://cdn.ejemplo.com/f.ico">
            <link rel="stylesheet" href="/x.css">
        </head></html>`;
        const out = iconCandidatesFromHtml(html, 'https://ejemplo.com/');
        // icon y shortcut icon sin sizes conocido empatan a rank 16 y el
        // orden estable conserva el del HTML.
        expect(out.map((c) => c.href)).toEqual([
            'https://ejemplo.com/apple.png',           // 1000 + 180 por defecto
            'https://ejemplo.com/favicon-16x16.png',   // rank 16
            'https://cdn.ejemplo.com/f.ico',           // rank 16
        ]);
        // Sin sizes ni patron en el href el lado es desconocido (null): el 180 solo se asume para el rank.
        expect(out[0].size).toBeNull();
    });
    it('tamaños: sizes="any" y SVG se tratan como 512; el patron -WxW del href manda si es mayor', () => {
        const html = `<link rel="icon" href="/logo.svg" type="image/svg+xml">
            <link rel="icon" href="/icon-96x96.png" sizes="32x32">`;
        const out = iconCandidatesFromHtml(html, 'https://ejemplo.com/');
        expect(out[0].href).toBe('https://ejemplo.com/logo.svg');
        expect(out[0].size).toBe(512);
        expect(out[1].size).toBe(96);
    });
    it('rel con mask-icon (aunque tambien diga icon): la mascara monocroma de Safari no es el logo', () => {
        const out = iconCandidatesFromHtml('<link rel="icon mask-icon" href="/m.svg">', 'https://ejemplo.com/');
        expect(out).toEqual([]);
    });
    it('href invalido se descarta sin romper el resto', () => {
        const out = iconCandidatesFromHtml('<link rel="icon" href="http://[::1">', 'https://ejemplo.com/');
        expect(out).toEqual([]);
    });
});

describe('imageSide: lado por cabecera sin decodificar', () => {
    it('PNG: el menor de ancho/alto', () => {
        expect(imageSide(png(180, 120))).toBe(120);
    });
    it('ICO: la mayor entrada (0 significa 256)', () => {
        const b = new Uint8Array(6 + 2 * 16);
        b[2] = 1; b[4] = 2; // tipo icono, 2 entradas
        b[6] = 16; b[7] = 16;      // 16x16
        b[22] = 0; b[23] = 0;      // 0 -> 256x256
        expect(imageSide(b)).toBe(256);
        expect(imageSide(new Uint8Array([0, 0, 1, 0, 0, 0]))).toBeNull(); // 0 entradas
    });
    it('GIF: el menor lado; formatos desconocidos: null', () => {
        const g = new Uint8Array([0x47, 0x49, 0x46, 0x38, 0x39, 0x61, 32, 0, 48, 0]);
        expect(imageSide(g)).toBe(32);
        expect(imageSide(new Uint8Array([1, 2, 3]))).toBeNull();
    });
});

describe('sniffType via fetchSiteIcon: el tipo se huele por cabecera, no se fia del content-type', () => {
    const serve = (bytes: Uint8Array, contentType: string) => {
        const f = vi.fn(async (url: string) =>
            url === 'https://ejemplo.com/'
                ? res('<html></html>', { headers: { 'content-type': 'text/html' } })
                : url === 'https://ejemplo.com/apple-touch-icon.png'
                    ? res(null, { status: 404 })
                    : res(bytes, { headers: { 'content-type': contentType } }));
        return fetchSiteIcon('ejemplo.com', f as never, publicLookup);
    };
    it('ICO, JPEG, GIF y WebP se reconocen por magia binaria', async () => {
        const ico = new Uint8Array(200); ico[2] = 1; ico[4] = 1; ico[6] = 64; ico[7] = 64;
        await expect(serve(ico, 'application/octet-stream')).resolves.toMatchObject({ contentType: 'image/x-icon' });
        const jpg = new Uint8Array(200); jpg[0] = 0xff; jpg[1] = 0xd8;
        await expect(serve(jpg, 'application/octet-stream')).resolves.toMatchObject({ contentType: 'image/jpeg' });
        const gif = new Uint8Array(200); gif[0] = 0x47; gif[1] = 0x49; gif[2] = 0x46; gif[6] = 64; gif[8] = 64;
        await expect(serve(gif, 'application/octet-stream')).resolves.toMatchObject({ contentType: 'image/gif' });
        const webp = new Uint8Array(200);
        webp[0] = 0x52; webp[1] = 0x49; webp[2] = 0x46; webp[3] = 0x46; webp[8] = 0x57;
        await expect(serve(webp, 'application/octet-stream')).resolves.toMatchObject({ contentType: 'image/webp' });
    });
    it('SVG se reconoce por el texto (con o sin prologo XML) y no tiene lado conocido', async () => {
        const svg = new TextEncoder().encode('<?xml version="1.0"?><svg viewBox="0 0 64 64"></svg>'.padEnd(100, ' '));
        await expect(serve(svg, 'application/octet-stream')).resolves.toMatchObject({ contentType: 'image/svg+xml', size: null });
        const svg2 = new TextEncoder().encode('<svg viewBox="0 0 64 64"></svg>'.padEnd(100, ' '));
        await expect(serve(svg2, 'text/plain')).resolves.toMatchObject({ contentType: 'image/svg+xml' });
    });
});

describe('fetchSiteIcon: anti-SSRF y limites duros con fetch/DNS inyectados', () => {
    it('dominio inseguro: null sin tocar la red', async () => {
        const f = vi.fn();
        expect(await fetchSiteIcon('127.0.0.1', f as never, publicLookup)).toBeNull();
        expect(f).not.toHaveBeenCalled();
    });
    it('host que resuelve a IP privada: null aunque fetch diera 200 (SSRF)', async () => {
        const f = vi.fn(async () => res(new Uint8Array(png(64, 64)), { headers: { 'content-type': 'image/png' } }));
        expect(await fetchSiteIcon('ejemplo.com', f as never, privateLookup)).toBeNull();
    });
    it('HTML con apple-touch-icon: lo descarga y reporta su lado', async () => {
        const html = '<link rel="apple-touch-icon" href="/apple.png">';
        const f = vi.fn(async (url: string) =>
            url === 'https://ejemplo.com/' ? res(html, { headers: { 'content-type': 'text/html' } })
                : res(png(180, 180), { headers: { 'content-type': 'image/png' } }));
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(icon?.contentType).toBe('image/png');
        expect(icon?.size).toBe(180);
        expect(icon?.url).toBe('https://ejemplo.com/apple.png');
    });
    it('sin <link>: cae a /apple-touch-icon.png y /favicon.ico del origen', async () => {
        const f = vi.fn(async (url: string) => {
            if (url === 'https://ejemplo.com/') return res('<html></html>', { headers: { 'content-type': 'text/html' } });
            if (url === 'https://ejemplo.com/apple-touch-icon.png') return res(null, { status: 404 });
            return res(png(48, 48), { headers: { 'content-type': 'image/x-icon' } });
        });
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(icon?.url).toBe('https://ejemplo.com/favicon.ico');
    });
    it('un salto a http NUNCA se pide: esa carga muere y solo quedan los fallbacks del origen', async () => {
        const urls: string[] = [];
        const f = vi.fn(async (url: string) => {
            urls.push(url);
            if (url === 'https://ejemplo.com/') {
                return new Response(null, { status: 302, headers: { location: 'http://interno.local/' } });
            }
            return res(png(64, 64), { headers: { 'content-type': 'image/png' } });
        });
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(urls).not.toContain('http://interno.local/');
        expect(icon?.url).toBe('https://ejemplo.com/apple-touch-icon.png');
    });
    it('redireccion relativa a otro path https se sigue y usa su origen para los fallbacks', async () => {
        const f = vi.fn(async (url: string) => {
            if (url === 'https://ejemplo.com/') {
                return new Response(null, { status: 301, headers: { location: '/inicio' } });
            }
            if (url === 'https://ejemplo.com/inicio') {
                return res('<link rel="icon" href="/icon.png">', { headers: { 'content-type': 'text/html' } });
            }
            return res(png(64, 64), { headers: { 'content-type': 'image/png' } });
        });
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(icon?.url).toBe('https://ejemplo.com/icon.png');
    });
    it('candidatos rechazados: < 64 bytes, HTML de error disfrazado de imagen, lado < 32 px', async () => {
        const f = vi.fn(async (url: string) => {
            if (url === 'https://ejemplo.com/') return res('<html></html>', { headers: { 'content-type': 'text/html' } });
            if (url === 'https://ejemplo.com/apple-touch-icon.png') {
                return res(new Uint8Array(10), { headers: { 'content-type': 'image/png' } }); // demasiado pequeño
            }
            return res('<html><body>404 bonito</body></html>', { headers: { 'content-type': 'image/png' } });
        });
        expect(await fetchSiteIcon('ejemplo.com', f as never, publicLookup)).toBeNull();
        const f2 = vi.fn(async (url: string) => {
            if (url === 'https://ejemplo.com/') return res('<html></html>', { headers: { 'content-type': 'text/html' } });
            if (url === 'https://ejemplo.com/apple-touch-icon.png') return res(null, { status: 404 });
            return res(png(16, 16), { headers: { 'content-type': 'image/png' } }); // se veria borroso
        });
        expect(await fetchSiteIcon('ejemplo.com', f2 as never, publicLookup)).toBeNull();
    });
    it('content-length por encima del tope: se descarta sin leer el cuerpo', async () => {
        const big = new Response(null, {
            headers: { 'content-type': 'text/html', 'content-length': String(2 * 1024 * 1024) },
        });
        const f = vi.fn(async (url: string) =>
            url === 'https://ejemplo.com/' ? big
                : res(png(64, 64), { headers: { 'content-type': 'image/png' } }));
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(icon?.url).toBe('https://ejemplo.com/apple-touch-icon.png');
    });
    it('fetch que lanza y DNS que falla: null, nunca una excepcion suelta', async () => {
        const f = vi.fn(async () => { throw new Error('red caida'); });
        expect(await fetchSiteIcon('ejemplo.com', f as never, publicLookup)).toBeNull();
        const badDns = async () => { throw new Error('ENOTFOUND'); };
        expect(await fetchSiteIcon('ejemplo.com', f as never, badDns)).toBeNull();
    });
    it('redireccion sin location, con location invalida o cadena de mas de 3 saltos: esa carga muere', async () => {
        const fSin = vi.fn(async () => new Response(null, { status: 302 }));
        expect(await fetchSiteIcon('ejemplo.com', fSin as never, publicLookup)).toBeNull();
        expect(fSin).toHaveBeenCalledTimes(3); // portada + 2 fallbacks, todas 302 sin destino
        const fMala = vi.fn(async () => new Response(null, { status: 302, headers: { location: 'http://[' } }));
        expect(await fetchSiteIcon('ejemplo.com', fMala as never, publicLookup)).toBeNull();
        const fLoop = vi.fn(async () => new Response(null, { status: 302, headers: { location: '/otra' } }));
        expect(await fetchSiteIcon('ejemplo.com', fLoop as never, publicLookup)).toBeNull();
    });
    it('la URL final que informa el cliente tambien se revalida: si es insegura, no vale', async () => {
        // Solo el icono llega con res.url insegura: si se quitara la
        // revalidacion (res.url && !isSafeIconUrl(res.url)) el resultado seria
        // ese icono con URL http://169.254.169.254, asi que este test lo caza.
        const f = vi.fn(async (url: string) => {
            if (url === 'https://ejemplo.com/') {
                return res('<html></html>', { headers: { 'content-type': 'text/html' } });
            }
            if (url === 'https://ejemplo.com/apple-touch-icon.png') return res(null, { status: 404 });
            const icono = res(png(64, 64), { headers: { 'content-type': 'image/png' } });
            Object.defineProperty(icono, 'url', { value: 'http://169.254.169.254/latest' });
            return icono;
        });
        expect(await fetchSiteIcon('ejemplo.com', f as never, publicLookup)).toBeNull();
        expect(f).toHaveBeenCalledWith('https://ejemplo.com/favicon.ico', expect.anything());
    });
    it('cuerpo que falla al leerse: candidato descartado, nunca una excepcion suelta', async () => {
        const rota = {
            ok: true, status: 200, url: '',
            headers: new Headers({ 'content-type': 'text/html' }),
            arrayBuffer: async () => { throw new Error('socket roto'); },
        };
        const f = vi.fn(async (url: string) =>
            url === 'https://ejemplo.com/' ? rota
                : res(png(64, 64), { headers: { 'content-type': 'image/png' } }));
        const icon = await fetchSiteIcon('ejemplo.com', f as never, publicLookup);
        expect(icon?.url).toBe('https://ejemplo.com/apple-touch-icon.png');
    });
    it('DNS colgado no ignora el corte: abortar durante la resolucion mata la peticion', async () => {
        const ctrl = new AbortController();
        const lookupQueAborta = async () => {
            ctrl.abort();
            await new Promise((r) => setTimeout(r, 50));
            return [{ address: '93.184.216.34', family: 4 }];
        };
        const f = vi.fn();
        expect(await fetchSiteIcon('ejemplo.com', f as never, lookupQueAborta, ctrl.signal)).toBeNull();
        expect(f).not.toHaveBeenCalled();
    });
    it('señal abortada de entrada: null inmediato', async () => {
        const f = vi.fn();
        const ctrl = new AbortController();
        ctrl.abort();
        expect(await fetchSiteIcon('ejemplo.com', f as never, publicLookup, ctrl.signal)).toBeNull();
        expect(f).not.toHaveBeenCalled();
    });
});

describe('domainFromWebsite: dominio registrable de la web corporativa', () => {
    it('quita www y exige dominio seguro', () => {
        expect(domainFromWebsite('https://www.uber.com/es')).toBe('uber.com');
        expect(domainFromWebsite('uber.com')).toBe('uber.com');
        expect(domainFromWebsite('HTTP://WWW.Apple.COM/mac')).toBe('apple.com');
        expect(domainFromWebsite('')).toBeNull();
        expect(domainFromWebsite(null)).toBeNull();
        expect(domainFromWebsite('127.0.0.1')).toBeNull();
        expect(domainFromWebsite('https://foo.local/')).toBeNull();
        expect(domainFromWebsite('http://[')).toBeNull();
    });
});
