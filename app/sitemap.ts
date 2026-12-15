import { MetadataRoute } from 'next';

import { siteUrl } from '@/lib/config/site';
import {
  PUBLIC_COMPANIES,
  publicCompanyPath,
} from '@/lib/public/public-companies';
import { INDEXABLE_PUBLIC_ROUTES } from '@/lib/public/public-pages';

/**
 * Solo las rutas públicas indexables, desde la lista única de
 * `lib/public/public-pages.ts`.
 *
 * /ejemplo y /estado declaraban `robots: index` en su metadata pero no
 * estaban en el sitemap: el buscador recibía la invitación a indexar sin
 * el anuncio de que existen. Las páginas legales siguen siendo borradores
 * con `robots: noindex`, así que tampoco se anuncian aquí hasta que el
 * titular las valide. /precios (beta gratuita) y /developers se anuncian
 * como el resto de públicas indexables.
 */
export default function sitemap(): MetadataRoute.Sitemap {
  const base = siteUrl();

  // Sin `lastModified`: son rutas sin fecha de edición real en un dato.
  // `lastModified: new Date()` decía «modificado ahora» en contenido que no
  // cambia, TODOS los días: una afirmación de frescura falsa en el canal que
  // leen los buscadores. Sin la clave, el buscador trata la fecha como
  // desconocida, que es la verdad.
  const routes = [
    ...INDEXABLE_PUBLIC_ROUTES,
    // Fichas públicas de empresa: solo el subconjunto curado, nunca un
    // ticker arbitrario ni la ficha completa tras sesión (/research).
    ...PUBLIC_COMPANIES.map((company) => ({
      path: publicCompanyPath(company.ticker),
      changeFrequency: 'monthly' as const,
      priority: 0.6,
    })),
  ];
  return routes.map((route) => ({
    url: `${base}${route.path}`,
    changeFrequency: route.changeFrequency,
    priority: route.priority,
  }));
}
