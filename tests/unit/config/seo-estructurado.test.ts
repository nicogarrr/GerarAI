import { describe, expect, it } from 'vitest';

import { metadataBaseUrl, siteUrl } from '@/lib/config/site';
import { buildLandingStructuredData, serializeStructuredData } from '@/lib/config/structured-data';

/**
 * SEO basico es-ES: una sola fuente de origen (sitemap, robots y
 * metadataBase) y datos estructurados sin hechos inventados. Las ofertas
 * solo aparecen con la pagina de precios encendida.
 */
describe('metadataBaseUrl', () => {
    it('sale de la misma fuente que sitemap/robots', () => {
        const env = { NEXT_PUBLIC_SITE_URL: 'https://ejemplo.es/', NODE_ENV: 'production' };
        expect(metadataBaseUrl(env)).toBe('https://ejemplo.es');
        expect(metadataBaseUrl(env)).toBe(siteUrl(env));
    });

    it('en produccion sin entorno no canoniza a localhost', () => {
        expect(metadataBaseUrl({ NODE_ENV: 'production' })).toBe('https://gerarai.duckdns.org');
        expect(metadataBaseUrl({ NODE_ENV: 'production', BETTER_AUTH_URL: 'http://localhost:3000' }))
            .toBe('https://gerarai.duckdns.org');
    });

    it('en desarrollo localhost sigue valiendo', () => {
        expect(metadataBaseUrl({ NODE_ENV: 'development' })).toBe('http://localhost:3000');
    });
});

describe('datos estructurados de la landing', () => {
    const base = {
        baseUrl: 'https://gerarai.duckdns.org/',
        description: 'Tesis trazables con fuentes.',
        locale: 'es',
        pricingEnabled: false,
    };

    it('organizacion, sitio y aplicacion en es-ES, sin ofertas ni valoraciones inventadas', () => {
        const data = buildLandingStructuredData(base);
        const graph = data['@graph'] as Array<Record<string, unknown>>;
        expect(data['@context']).toBe('https://schema.org');
        expect(graph.map((n) => n['@type'])).toEqual(['Organization', 'WebSite', 'SoftwareApplication']);
        expect(graph[1].inLanguage).toBe('es-ES');
        expect(graph[2].offers).toBeUndefined();
        expect(JSON.stringify(data)).not.toMatch(/aggregateRating|review|ratingValue/);
        for (const node of graph) {
            expect(String(node.url)).toMatch(/^https:\/\/gerarai\.duckdns\.org\//);
        }
    });

    it('con precios encendidos declara Gratis/Nucleo/Pro en EUR', () => {
        const data = buildLandingStructuredData({ ...base, pricingEnabled: true });
        const graph = data['@graph'] as Array<Record<string, unknown>>;
        expect(graph[2].offers).toEqual([
            { '@type': 'Offer', name: 'Gratis', price: '0', priceCurrency: 'EUR' },
            { '@type': 'Offer', name: 'Núcleo', price: '9.99', priceCurrency: 'EUR' },
            { '@type': 'Offer', name: 'Pro', price: '19.99', priceCurrency: 'EUR' },
        ]);
    });

    it('la serializacion escapa < y sigue siendo JSON valido', () => {
        const out = serializeStructuredData({ description: '</script><script>alert(1)' });
        expect(out).not.toContain('</script>');
        expect(JSON.parse(out).description).toBe('</script><script>alert(1)');
    });
});
