/**
 * Datos estructurados (JSON-LD) de la landing publica.
 *
 * Solo hechos verificables: organizacion, sitio y aplicacion web con su
 * descripcion i18n. Sin valoraciones, reseñas ni usuarios inventados. Las
 * ofertas solo se declaran cuando la pagina de precios esta encendida
 * (`PRICING_PAGE_ENABLED`): anunciar precios a buscadores mientras el
 * cobro no existe seria prometer un producto que no se puede comprar.
 * Cifras segun el informe de competencia España (2026-12-12): Gratis,
 * Nucleo 9,99 EUR/mes y Pro 19,99 EUR/mes.
 */
export function buildLandingStructuredData({
    baseUrl,
    description,
    locale,
    pricingEnabled,
}: {
    baseUrl: string;
    description: string;
    locale: string;
    pricingEnabled: boolean;
}): Record<string, unknown> {
    const base = baseUrl.replace(/\/+$/, '');
    const inLanguage = locale === 'en' ? 'en' : 'es-ES';
    return {
        '@context': 'https://schema.org',
        '@graph': [
            {
                '@type': 'Organization',
                '@id': `${base}/#organizacion`,
                name: 'GerarAI',
                url: `${base}/`,
                logo: `${base}/assets/icons/icon-512.png`,
            },
            {
                '@type': 'WebSite',
                '@id': `${base}/#sitio`,
                name: 'GerarAI',
                url: `${base}/`,
                description,
                inLanguage,
                publisher: { '@id': `${base}/#organizacion` },
            },
            {
                '@type': 'SoftwareApplication',
                '@id': `${base}/#aplicacion`,
                name: 'GerarAI',
                url: `${base}/`,
                description,
                inLanguage,
                applicationCategory: 'FinanceApplication',
                operatingSystem: 'Web',
                ...(pricingEnabled
                    ? {
                          offers: [
                              { '@type': 'Offer', name: 'Gratis', price: '0', priceCurrency: 'EUR' },
                              { '@type': 'Offer', name: 'Núcleo', price: '9.99', priceCurrency: 'EUR' },
                              { '@type': 'Offer', name: 'Pro', price: '19.99', priceCurrency: 'EUR' },
                          ],
                      }
                    : {}),
            },
        ],
    };
}

/** JSON-LD listo para incrustar: `<` escapado para no cerrar el script. */
export function serializeStructuredData(data: Record<string, unknown>): string {
    return JSON.stringify(data).replace(/</g, '\\u003c');
}
