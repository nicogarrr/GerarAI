import { describe, expect, it } from 'vitest';

import {
  MOBILE_TAB_ITEMS,
  NAV_SECTIONS,
  flattenNavItems,
  isNavItemActive,
  sectionForRoute,
} from '@/lib/constants';
import { buildCrumbs } from '@/lib/nav/build-crumbs';
import navEn from '@/lib/i18n/messages/en/nav.json';
import navEs from '@/lib/i18n/messages/es/nav.json';
import researchEn from '@/lib/i18n/messages/en/research.json';
import researchEs from '@/lib/i18n/messages/es/research.json';

describe('hub de Comunidad', () => {
  it('es el séptimo hub, tras Estrategia, sin duplicar hrefs', () => {
    const hubs = NAV_SECTIONS.flatMap((section) => section.items).map((item) => item.href);
    expect(hubs).toEqual([
      '/inicio',
      '/portfolio',
      '/discover',
      '/mercados',
      '/research',
      '/propicks/estrategias',
      '/comunidad',
    ]);
    const menuHrefs = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
    expect(new Set(menuHrefs).size).toBe(menuHrefs.length);
    expect(menuHrefs.filter((href) => href === '/comunidad')).toHaveLength(1);
  });

  it('está en el catálogo con su propio hub y descripción', () => {
    const entry = flattenNavItems().find((item) => item.href === '/comunidad');
    expect(entry?.labelKey).toBe('nav.items.comunidad');
    expect(entry?.hub).toBe('/comunidad');
    expect(entry?.descriptionKey).toBe('nav.descriptions.comunidad');
    expect(sectionForRoute('/comunidad')).toBe('/comunidad');
    expect(isNavItemActive('/comunidad', '/comunidad')).toBe(true);
  });

  it('sus migas son Inicio > Comunidad, sin niveles inventados', () => {
    expect(buildCrumbs('/comunidad')).toEqual([
      { href: '/inicio', labelKey: 'nav.items.inicio' },
      { href: '/comunidad', labelKey: 'nav.items.comunidad' },
    ]);
  });

  it('no desplaza ninguna pestaña de la barra inferior móvil', () => {
    // Orden del recorrido de inversión (P0 #8730), sin desplazar pestañas.
    expect(MOBILE_TAB_ITEMS.map((item) => item.href)).toEqual([
      '/inicio',
      '/discover',
      '/research',
      '/watchlist',
      '/portfolio',
    ]);
  });

  it('tiene etiqueta y textos del hub en es y en', () => {
    expect(navEs.items.comunidad).toBe('Comunidad');
    expect(navEn.items.comunidad).toBe('Community');
    expect(navEs.descriptions.comunidad).toBeTruthy();
    expect(navEn.descriptions.comunidad).toBeTruthy();
    for (const key of [
      'hubDescription',
      'hubJumpTitle',
      'hubJumpAction',
      'hubJumpInvalid',
      'hubWatchlistTitle',
      'hubWatchlistEmpty',
      'hubWatchlistUnavailable',
      'hubNoPosts',
      'hubForumUnavailable',
      'hubRulesTitle',
      'hubRules',
    ] as const) {
      expect(researchEs.forum[key], `es ${key}`).toBeTruthy();
      expect(researchEn.forum[key], `en ${key}`).toBeTruthy();
    }
  });
});
