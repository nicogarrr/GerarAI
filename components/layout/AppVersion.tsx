import { APP_BUILD_SHA_SHORT, APP_VERSION } from '@/lib/config/brand';

/**
 * Única forma de pintar la versión visible («v0.7.0 · d157bc7c»): la usan
 * el pie público (landing, forgot-password…) y Ajustes. Antes cada sitio
 * repetía el JSX leyendo las mismas constantes de lib/config/brand, así
 * que dos SHAs distintos en pantalla nunca fueron dos fuentes de versión:
 * eran dos builds sirviendo a la vez (p. ej. un contenedor viejo aún
 * compartiendo el alias `gerarai-frontend` tras un swap, entre los que
 * Docker reparte peticiones). Con un solo componente, si pie y Ajustes
 * difieren, la causa está en el despliegue, no en el código; se detecta
 * comparando la cabecera `x-gerarai-build` (middleware) o el `build` de
 * /api/health entre peticiones repetidas.
 */
export function AppVersion() {
    if (!APP_VERSION && !APP_BUILD_SHA_SHORT) return null;
    return (
        <>
            {APP_VERSION ? (<>{' · '}v{APP_VERSION}</>) : null}
            {APP_BUILD_SHA_SHORT ? (<>{' · '}{APP_BUILD_SHA_SHORT}</>) : null}
        </>
    );
}

export function hasAppVersion(): boolean {
    return Boolean(APP_VERSION || APP_BUILD_SHA_SHORT);
}
