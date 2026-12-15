import { MetadataRoute } from 'next';

import { siteUrl } from '@/lib/config/site';
import {
  ROBOTS_ALLOWED_PUBLIC_ROUTES,
  ROBOTS_DISALLOWED_ROUTES,
} from '@/lib/public/public-pages';

/**
 * Público y privado comparten origen, así que `Disallow: /` dejaría fuera
 * también la landing y las páginas públicas. Al revés: se permite el árbol
 * público de `app/(public)` y se bloquean explícitamente las rutas
 * autenticadas, que ya devuelven un muro de sesión en lugar de contenido.
 *
 * En Google manda la regla más específica, así que `disallow: '/research'`
 * gana sobre `allow: '/'` para esa ruta. `'/research'` cubre también
 * `/research/...` y sus subpáginas.
 *
 * Las listas viven en `lib/public/public-pages.ts`, compartidas con el
 * sitemap: antes /ejemplo y /precios faltaban aquí y medio árbol
 * autenticado actual (/inicio, /comunidad, /mercados…) no estaba bloqueado.
 */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: '*',
        allow: [...ROBOTS_ALLOWED_PUBLIC_ROUTES],
        disallow: [...ROBOTS_DISALLOWED_ROUTES],
      },
    ],
    sitemap: `${siteUrl()}/sitemap.xml`,
  };
}
