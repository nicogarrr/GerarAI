// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { domainFromWebsite, fetchSiteIcon, iconCandidatesFromHtml, type LookupLike } from '@/lib/logos/site-icon';

const publicLookup: LookupLike = async () => [{ address: '93.184.216.34', family: 4 }];

const redirect = (location: string | null) => {
    const r = new Response(null, { status: 301, headers: location ? { location } : {} });
    Object.defineProperty(r, 'url', { value: '' });
    return r;
};

describe('lote 15: site-icon, bordes de parseo y redirecciones', () => {
    it('iconCandidatesFromHtml salta los href que no parsean (linea 79)', () => {
        const candidatos = iconCandidatesFromHtml(
            '<link rel="icon" href="http://[invalido"><link rel="icon" href="/ok.png" sizes="32x32">',
            'https://acme.com',
        );
        expect(candidatos.map((c) => c.href)).toEqual(['https://acme.com/ok.png']);
    });

    it('redireccion sin cabecera location: null (linea 211)', async () => {
        const fetchImpl = (async () => redirect(null)) as unknown as typeof fetch;
        expect(await fetchSiteIcon('acme.com', fetchImpl, publicLookup)).toBeNull();
    });

    it('cadena de redirecciones sin fin: corta en MAX_REDIRECTS y null', async () => {
        let llamadas = 0;
        const fetchImpl = (async () => { llamadas += 1; return redirect('https://acme.com/bucle'); }) as unknown as typeof fetch;
        expect(await fetchSiteIcon('acme.com', fetchImpl, publicLookup)).toBeNull();
        expect(llamadas).toBeGreaterThan(1);
        expect(llamadas).toBeLessThanOrEqual(12); // 3 candidatos x (MAX_REDIRECTS+1) saltos
    });

    it('location que no parsea: null (linea 219)', async () => {
        const fetchImpl = (async () => redirect('http://[')) as unknown as typeof fetch;
        expect(await fetchSiteIcon('acme.com', fetchImpl, publicLookup)).toBeNull();
    });

    it('domainFromWebsite con URL rota: null (linea 262)', () => {
        expect(domainFromWebsite('https://')).toBeNull();
        expect(domainFromWebsite('https://[')).toBeNull();
    });
});
