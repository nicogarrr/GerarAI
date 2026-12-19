import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  MOBILE_TAB_ITEMS,
  NAV_SECTIONS,
  flattenNavItems,
  isNavItemActive,
  sectionForRoute,
} from '@/lib/constants';
import { buildCrumbs } from '@/lib/nav/build-crumbs';
import { navItemMatchesSearch } from '@/lib/search/nav-search';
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

  it('el buscador encuentra Comunidad como «foro» y Estrategia como «objetivos»', () => {
    const comunidad = flattenNavItems().find((item) => item.href === '/comunidad');
    expect(comunidad?.searchAliasKey).toBe('nav.subroutes.foro');
    expect(navItemMatchesSearch([navEs.subroutes.foro], 'foro')).toBe(true);

    // Los objetivos financieros viven en Estrategia, no en Comunidad.
    const estrategia = flattenNavItems().find((item) => item.href === '/propicks/estrategias');
    expect(estrategia?.searchAliasKey).toBe('nav.searchAliases.financialGoals');
    expect(navEs.searchAliases.financialGoals).toBe(researchEs.goals.title);
    expect(navEn.searchAliases.financialGoals).toBe(researchEn.goals.title);
    expect(navItemMatchesSearch([navEs.searchAliases.financialGoals], 'objetivos')).toBe(true);
    expect(navItemMatchesSearch([navEn.searchAliases.financialGoals], 'goals')).toBe(true);
  });

  it('watchlist vacía colapsada y objetivos fuera de Comunidad', () => {
    const comunidadPage = readFileSync(
      join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8',
    );
    expect(comunidadPage).toContain('community-watchlist-empty-collapsed');
    expect(comunidadPage).not.toContain('FinancialGoalsPanel');

    const estrategiaPage = readFileSync(
      join(process.cwd(), 'app/(root)/propicks/estrategias/page.tsx'), 'utf8',
    );
    expect(estrategiaPage).toContain('<FinancialGoalsPanel />');
  });

  it('listas compartibles: el alta va plegada, no domina Comunidad sin listas', () => {
    const sharedLists = readFileSync(
      join(process.cwd(), 'components/research/SharedListsPanel.tsx'), 'utf8',
    );
    expect(sharedLists).toContain('shared-lists-create-details');
  });

  it('estrategia sin veredictos: vacío discriminante y objetivos plegados', () => {
    const estrategiaPage = readFileSync(
      join(process.cwd(), 'app/(root)/propicks/estrategias/page.tsx'), 'utf8',
    );
    expect(estrategiaPage).toContain('parseStrategyPanel');
    expect(estrategiaPage).toContain('emptyReady');
    expect(estrategiaPage).toContain('emptyMissing');
    const goals = readFileSync(
      join(process.cwd(), 'components/research/FinancialGoalsPanel.tsx'), 'utf8',
    );
    expect(goals).toContain('goals-create-details');
  });

  it('grafo sin nodos: fila compacta sin stats a cero ni tabla de relaciones vacía', () => {
    const grafoPage = readFileSync(
      join(process.cwd(), 'app/(root)/knowledge-graph/page.tsx'), 'utf8',
    );
    expect(grafoPage).toContain('knowledge-graph-empty');
    expect(grafoPage).toContain('knowledge-graph-no-edges');
    expect(grafoPage).not.toContain('p-10 text-center');
  });

  it('cartera de Inicio compacta: total y G/P en una fila de cifras', () => {
    const overview = readFileSync(
      join(process.cwd(), 'components/PersonalizedOverview.tsx'), 'utf8',
    );
    expect(overview).toContain('home-portfolio-compact');
  });

  it('biblioteca conserva el aviso neutro de indexado', () => {
    const knowledge = readFileSync(join(process.cwd(), 'app/(root)/knowledge/page.tsx'), 'utf8');
    expect(knowledge).not.toContain('amber');
    expect(knowledge).toContain('knowledge-index-pending');
  });

  it('el foro permite elegir el nombre de usuario sin salir ni publicar antes de guardarlo', () => {
    const forum = readFileSync(join(process.cwd(), 'components/research/CompanyForum.tsx'), 'utf8');
    expect(forum).not.toMatch(/href="\/settings\/perfil(?:#username)?"/);
    expect(forum).toContain('data-testid="forum-username-inline"');
    expect(forum).toContain('<UsernameForm initial={null} onSaved={setUsername} />');
    expect(forum).toContain('disabled={busy || !username || !draft.trim()}');
  });

  it('Comunidad no pinta el resumen de alertas a cero cuando no hay actividad', () => {
    const comunidad = readFileSync(join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8');
    expect(comunidad).toContain('noActivityAnywhere && activeAlerts === 0');
  });

  it('sin debate: rampa llana, foros de cartera y listas con username directo', () => {
    const comunidad = readFileSync(join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8');
    expect(comunidad).toContain('community-quiet-steps');
    expect(comunidad).toContain('community-quiet-owned-forum-link');
    expect(comunidad).toContain('getPortfolioSummary');
    expect(comunidad).toContain('canPublish={publicUsername !== null}');
    const lists = readFileSync(join(process.cwd(), 'components/research/SharedListsPanel.tsx'), 'utf8');
    expect(lists).toContain('shared-lists-username-needed');
    const estrategia = readFileSync(join(process.cwd(), 'app/(root)/propicks/estrategias/page.tsx'), 'utf8');
    expect(estrategia).toContain('strategy-ramp');
    expect(estrategia).toContain('strategy-comparison-mobile');
    expect(estrategia).not.toContain('overflow-x-auto');
    expect(estrategia).not.toContain('min-w-[640px]');
  });

  it('Comunidad vacia: sin secciones de vacio duplicadas', () => {
    const comunidad = readFileSync(join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8');
    // Sin actividad, las seguidas no se repiten bajo la seccion tranquila
    // y la segunda lista de tesis vacia no pinta otra tarjeta con su alta.
    expect(comunidad).toContain('noActivityAnywhere && !watchlist.unavailable ? null');
    expect(comunidad).toContain('communityTheses?.length === 0 ? null');
    const inbox = readFileSync(join(process.cwd(), 'components/research/ThesisSocialInbox.tsx'), 'utf8');
    expect(inbox).not.toContain('noNotifications');
    const lists = readFileSync(join(process.cwd(), 'components/research/SharedListsPanel.tsx'), 'utf8');
    expect(lists).toContain('shared-lists-empty-collapsed');
    const theses = readFileSync(join(process.cwd(), 'components/research/CommunityTheses.tsx'), 'utf8');
    expect(theses).not.toContain('emptyHint');
    expect(theses).not.toContain('emptyFindCompany');
  });

  it('carga por fases: carcasa inmediata y secciones en Suspense', () => {
    const comunidad = readFileSync(join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8');
    // El hub no espera a la llamada mas lenta para pintar cabecera,
    // indice y buscador: cada seccion con datos entra por su Suspense.
    expect(comunidad).toContain('<Suspense fallback={<SectionSkeleton');
    expect(comunidad).toContain('<HubActivitySections userId={userId} />');
    expect(comunidad).toContain('<LibraryThesesSection />');
    expect(comunidad).toContain('<SocialInboxSection />');
    // El agregado del foro se lee una vez por peticion y se comparte
    // entre actividad, alertas y reputacion (sin triplicar la llamada).
    expect(comunidad).toContain('const loadCommunityHubData = cache(');
    expect(comunidad.match(/getCommunityHub\(/g)).toHaveLength(1);
    // Inversores y sus hijos tienen esqueleto propio (max-w-5xl), no el
    // generico de 1600px que saltaba de ancho al llegar el contenido.
    const inversoresLoading = readFileSync(
      join(process.cwd(), 'app/(root)/inversores/loading.tsx'), 'utf8',
    );
    expect(inversoresLoading).toContain('max-w-5xl');
    expect(inversoresLoading).toContain('TimedFallback');
  });

  it('sin subnav duplicada e identidad limpia', () => {
    const comunidad = readFileSync(
      join(process.cwd(), 'app/(root)/comunidad/page.tsx'), 'utf8',
    );
    // Inversores/Cartas/Aprender ya van en el acordeón del lateral.
    expect(comunidad).not.toContain('HubChildren');
    // Un username demo/E2E/prueba heredado no se presenta como
    // identidad real: se elige uno limpio (validateUsernameForClaim).
    expect(comunidad).toContain('validateUsernameForClaim(username)');
    const foro = readFileSync(
      join(process.cwd(), 'app/(root)/research/[ticker]/foro/page.tsx'), 'utf8',
    );
    expect(foro).toContain('validateUsernameForClaim(username)');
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
      'hubJumpEmpty',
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
