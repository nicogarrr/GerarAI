/**
 * Enlace del shell público conservando el idioma inglés por navegación:
 * con la página en inglés, los enlaces de cabecera/pie llevan `?lang=en`
 * para que las páginas neutras concuerden (lo lee getLocale, sin tocar la
 * cookie). En español quedan limpios salvo si el usuario llegó con
 * `?lang=es`: hay que arrastrarlo si la cookie o el navegador prefieren EN.
 * Conserva la consulta y el fragmento de las rutas públicas, incluidos los
 * parámetros `next` de acceso y `invitacion` de alta.
 */
export function publicNavHref(href: string, locale: string, requestedPath = ''): string {
    return localizedPublicHref(href, locale, hasPublicSpanishOverride(requestedPath));
}

export function hasPublicSpanishOverride(requestedPath: string): boolean {
    return new URLSearchParams(requestedPath.split('?')[1]).get('lang') === 'es';
}

export function localizedPublicHref(href: string, locale: string, explicitSpanish: boolean): string {
    if (locale !== 'en' && !(locale === 'es' && explicitSpanish)) return href;
    const hashIndex = href.indexOf('#');
    const fragment = hashIndex === -1 ? '' : href.slice(hashIndex);
    const pathAndQuery = hashIndex === -1 ? href : href.slice(0, hashIndex);
    const queryIndex = pathAndQuery.indexOf('?');
    const path = queryIndex === -1 ? pathAndQuery : pathAndQuery.slice(0, queryIndex);
    const query = new URLSearchParams(queryIndex === -1 ? '' : pathAndQuery.slice(queryIndex + 1));
    query.set('lang', locale);
    return `${path}?${query.toString()}${fragment}`;
}
