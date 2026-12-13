/**
 * Constantes centralizadas del proyecto
 * Reemplaza magic numbers y strings hardcodeados
 */

import {
  Activity,
  Bell,
  BookOpen,
  Briefcase,
  Bitcoin,
  Brain,
  Building2,
  CircleHelp,
  Clock,
  Compass,
  Download,
  FileSearch,
  Flag,
  FlaskConical,
  Filter,
  CalendarDays,
  Gauge,
  Globe,
  GraduationCap,
  History,
  Hourglass,
  Home,
  Layers,
  Lightbulb,
  LineChart,
  Newspaper,
  PiggyBank,
  Receipt,
  Settings,
  Shield,
  Sparkles,
  Star,
  Target,
  Landmark,
  Wallet,
    Users,
    UsersRound,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { TranslationKey } from '@/lib/i18n/messages';

// Timeouts (en milisegundos)
export const TIMEOUTS = {
  API_REQUEST: 10000, // 10 segundos para requests de API
  API_REQUEST_FAST: 8000, // 8 segundos para requests rápidos
  DATABASE_CONNECTION: 30000, // 30 segundos para conexión a DB
  SERVER_SELECTION: 30000, // 30 segundos para selección de servidor MongoDB
} as const;

// Validación de símbolos
export const SYMBOL_VALIDATION = {
  MIN_LENGTH: 1,
  MAX_LENGTH: 10,
  PATTERN: /^[A-Z0-9.-]+$/, // Solo letras mayúsculas, números, puntos y guiones
} as const;

// Etiquetas en espanol, alineadas con el titulo (H1) de cada pagina.
//
// Estructura de ARBOL, no de lista plana con prefijos: `children` crea la
// indentacion real y hace que "Cartera" agrupe sus cuatro vistas en vez de
// repetir "Cartera · " en cada etiqueta. Un href solo debe aparecer una vez:
// `Sidebar`, `NavItems` y `Breadcrumbs` leen de aqui, y las paginas huerfanas
// se descubren comparando las rutas del app/ con esta lista.
export type NavItem = {
  href: string;
  /** Clave i18n de la etiqueta (messages nav.*); se resuelve con t() en el componente. */
  labelKey: TranslationKey;
  icon: LucideIcon;
  /**
   * Hub primario (una de las entradas de NAV_SECTIONS) al que pertenece la
   * ruta: decide el resaltado del menu lateral y las migas. La navegacion
   * es unica (lateral en escritorio, cajon en movil): no hay subnav
   * superior, que duplicaba el menu (queja de Nico, 2026-12-13).
   * `null` = sin hub (destinos de apoyo como /help): no se resalta nada.
   */
  hub?: string | null;
  /** Clave i18n de la descripcion de una linea para tarjetas de hub (/discover). */
  descriptionKey?: TranslationKey;
  /**
   * Clave i18n de un alias solo para el buscador, cuando la etiqueta del
   * catalogo (alineada con el H1) no es como se busca el destino:
   * /research tambien se encuentra como «Empresas». Menu, migas y
   * /discover siguen usando `labelKey`.
   */
  searchAliasKey?: TranslationKey;
  /** Subárbol que navega desde este destino aunque su URL histórica sea hermana. */
  subtree?: string;
  children?: NavItem[];
};

export type NavSection = {
  /** Clave i18n del titulo de seccion; sin clave = seccion sin titulo visible. */
  titleKey?: TranslationKey;
  items: NavItem[];
};

export const NAV_SECTIONS: NavSection[] = [
  {
    // A17 (reestructuración UX): el menú diario deja de ser una lista plana
    // de 10 sin títulos. Tres grupos con las mismas claves de sección que ya
    // usa ROUTE_CATALOG (Principal/Análisis/Señales): Sidebar y el cajón
    // móvil ya pintaban títulos y separadores en modo colapsado, solo
    // faltaba agrupar. El orden relativo de los destinos no cambia.
    titleKey: 'nav.sections.principal',
    items: [
      { href: '/inicio', labelKey: 'nav.items.inicio', icon: Home },
      {
        href: '/portfolio',
        labelKey: 'nav.portfolio',
        icon: Briefcase,
        // Hijos: las vistas de Cartera que antes solo vivian en el subnav
        // superior (SectionNav, eliminado 2026-12-13 por duplicar este
        // menu). Indentadas bajo su hub, sin perder ningun enlace.
        children: [
          { href: '/portfolio/intelligence', labelKey: 'nav.items.inteligencia', icon: Brain },
          { href: '/risk', labelKey: 'nav.items.exposiciones', icon: Gauge },
          { href: '/taxes', labelKey: 'nav.items.impuestos', icon: Receipt },
          { href: '/calendar', labelKey: 'nav.items.calendario', icon: CalendarDays },
          { href: '/corporate-actions', labelKey: 'nav.items.accionesCorp', icon: Building2 },
          { href: '/portfolio/stress', labelKey: 'nav.items.estresHistorico', icon: Activity },
          { href: '/portfolio/what-if', labelKey: 'nav.items.whatIf', icon: FlaskConical },
          { href: '/paper-trading', labelKey: 'nav.items.cuentaDemo', icon: Wallet },
        ],
      },
      // Plan de inversión: vivía solo en el catálogo (migas/buscador) y no se
      // llegaba desde el menú (A12-vivo, rutas huérfanas: /plan, /screener e
      // /insider no tenían entrada en el menú principal). Sin entrada aquí un
      // usuario real no lo encuentra salvo por URL directa.
      { href: '/plan', labelKey: 'nav.items.plan', icon: Target },
      // Alertas entra en el menú (A16 H1 / A17): con gestión en lote es una
      // página de trabajo diario y solo vivía en la campana de la cabecera.
      // Ocupa el hueco que dejó Biblioteca al salir; la campana se queda
      // como acceso global.
      { href: '/alerts', labelKey: 'nav.items.alertas', icon: Bell },
    ],
  },
  {
    titleKey: 'nav.sections.analisis',
    items: [
      {
        href: '/research',
        labelKey: 'nav.research',
        icon: FileSearch,
        // Hijos del antiguo subnav de Research (ver nota en Cartera).
        children: [
          { href: '/research/news', labelKey: 'nav.items.noticias', icon: Newspaper },
          { href: '/track-record', labelKey: 'nav.items.trackRecord', icon: History },
        ],
      },
      // Recomendaciones del cerebro: la vista
      // vive en /recomendaciones (página en main desde #7766) y cuelga del hub
      // Research; sin entrada aquí solo se llegaba por URL o por el buscador.
      { href: '/recomendaciones', labelKey: 'nav.items.recomendaciones', icon: Sparkles },
      // Iconos distintos también entre destinos vecinos (A15): en Descubrir
      // LineChart se repetía en Screener/Mercados/Temas y CalendarDays en
      // DCA/Calendario macro; Mercados=Globe, Temas=Layers, DCA=PiggyBank.
      // Iconos distintos (A14): Recomendaciones y ProPicks compartían
      // Lightbulb uno junto al otro en el menú; dos rankings que compiten
      // no deben parecer el mismo destino. ProPicks conserva Lightbulb.
      // ProPicks (A13, hallazgo grave nº 1): la selección IA del embudo no
      // tenía entrada visible en ningún menú ni en Descubrir; solo se llegaba
      // por URL directa, buscador o Ayuda. Entra en el menú junto a
      // Recomendaciones (el otro ranking de picks) y sigue en el catálogo
      // para migas y buscador.
      { href: '/propicks', labelKey: 'nav.items.propicks', icon: Lightbulb },
      // Screener e Insider: igual que /plan, solo en el catálogo (A12-vivo).
      // En el catálogo Screener cuelga de /screeners (hub Descubrir) e Insider
      // de Señales (hub Descubrir); en el menú lateral entran como destinos
      // propios, como /recomendaciones.
      // subtree: el detalle de un filtro guardado vive en la URL historica
      // hermana /screeners/[id]; sin esto esa pantalla no encendia ningun
      // destino del menu ni de la barra inferior y no tenia migas (mismo
      // patron que Aprender -> /inversores/conceptos).
      { href: '/screener', labelKey: 'nav.screener', icon: LineChart, subtree: '/screeners' },
    ],
  },
  {
    titleKey: 'nav.sections.senales',
    items: [
      {
        href: '/discover',
        labelKey: 'nav.items.discover',
        icon: Filter,
        // Hijos: los destinos del antiguo menu superior de Descubrir
        // (Panorama, 13F, Estrategias, DCA, Temas, Cuellos, Calendario
        // macro, Cripto...) que no tenian entrada en este menu. Explorar
        // acciones, ProPicks e Insider ya son destinos propios arriba.
        // Biblioteca (/knowledge) NO vuelve: salio del menu por decision
        // de Nico (2026-12-12) y se llega desde Cerebro, buscador y grafo.
        children: [
          { href: '/mercados', labelKey: 'nav.items.panoramaMercado', icon: Globe },
          { href: '/inversores', labelKey: 'nav.items.inversores', icon: UsersRound },
          { href: '/ownership', labelKey: 'nav.items.ownership', icon: Landmark },
          { href: '/inversores/aprender', labelKey: 'nav.items.aprender', icon: GraduationCap, subtree: '/inversores/conceptos' },
          { href: '/propicks/estrategias', labelKey: 'nav.items.estrategias', icon: Compass },
          { href: '/dca', labelKey: 'nav.items.oportunidadesDca', icon: PiggyBank },
          { href: '/temas', labelKey: 'nav.items.temas', icon: Layers },
          { href: '/cuellos', labelKey: 'nav.items.cuellos', icon: Hourglass },
          { href: '/macro-calendar', labelKey: 'nav.items.calendarioMacro', icon: Clock },
          { href: '/cripto', labelKey: 'nav.items.cripto', icon: Bitcoin },
        ],
      },
      { href: '/insider', labelKey: 'nav.items.insider', icon: Users },
      { href: '/watchlist', labelKey: 'nav.items.watchlist', icon: Star },
      // Biblioteca (/knowledge) fuera del menú principal (decisión delegada
      // de Nicolás, 2026-12-12): es un hub de moderación/conocimiento, no un
      // destino diario. La ruta y la página no cambian: sigue en
      // ROUTE_CATALOG (migas y buscador) y se llega desde el Cerebro, la
      // búsqueda y el grafo. Deep-links intactos.
    ],
  },
];

// Convención /portfolio: la sección (NAV_SECTIONS) se llama «Cartera» y la
// pestaña dentro de ella (ROUTE_CATALOG) «Resumen». Contextos distintos.
export const ROUTE_CATALOG: NavSection[] = [
  {
    titleKey: 'nav.sections.principal',
    items: [
      { href: '/inicio', labelKey: 'nav.items.inicio', icon: Home, hub: '/inicio' },
      { href: '/discover', labelKey: 'nav.items.discover', icon: Filter, hub: '/discover' },
    ],
  },
  {
    titleKey: 'nav.sections.cartera',
    items: [
      { href: '/portfolio', labelKey: 'nav.items.resumen', icon: Briefcase, hub: '/portfolio' },
      { href: '/portfolio/intelligence', labelKey: 'nav.items.inteligencia', icon: Brain, hub: '/portfolio' },
      { href: '/risk', labelKey: 'nav.items.exposiciones', icon: Gauge, hub: '/portfolio' },
      { href: '/taxes', labelKey: 'nav.items.impuestos', icon: Receipt, hub: '/portfolio' },
      { href: '/corporate-actions', labelKey: 'nav.items.accionesCorp', icon: Building2, hub: '/portfolio' },
      { href: '/calendar', labelKey: 'nav.items.calendario', icon: CalendarDays, hub: '/portfolio' },
      { href: '/portfolio/stress', labelKey: 'nav.items.estresHistorico', icon: Activity, hub: '/portfolio' },
      // What-if catalogada como sus hermanas de riesgo para buscador y migas.
      { href: '/portfolio/what-if', labelKey: 'nav.items.whatIf', icon: FlaskConical, hub: '/portfolio' },
      // Cuenta demo manual: existía solo desde el menú de usuario y un enlace
      // en ProPicks; sin entrada aquí no tenía migas (guards rojos).
      { href: '/paper-trading', labelKey: 'nav.items.cuentaDemo', icon: Wallet, hub: '/portfolio' },
    ],
  },
  {
    titleKey: 'nav.sections.analisis',
    items: [
      {
        href: '/research',
        labelKey: 'nav.research',
        icon: FileSearch,
        hub: '/research',
        searchAliasKey: 'nav.items.empresas',
        children: [
          { href: '/research/news', labelKey: 'nav.items.noticias', icon: Newspaper, hub: '/research' },
        ],
      },
      {
        // Un solo destino (A13-F2b): /screeners redirige a
        // /screener?tab=filtros y ScreenerTabs presenta Explorar / Mis
        // filtros / Fosos como pestañas de un solo producto. La ruta
        // /screeners/[id] (detalle de un filtro guardado) sigue existiendo.
        href: '/screener',
        labelKey: 'nav.screener',
        icon: LineChart,
        hub: '/discover',
        descriptionKey: 'nav.descriptions.screener',
      },
      {
        href: '/mercados',
        labelKey: 'nav.items.panoramaMercado',
        icon: Globe,
        hub: '/discover',
        descriptionKey: 'nav.descriptions.panoramaMercado',
      },
      {
        href: '/knowledge',
        labelKey: 'nav.items.knowledge',
        icon: BookOpen,
        hub: '/knowledge',
        // Sin hijo /knowledge-graph (A12 en vivo): el Grafo rompe de forma
        // determinista (dos intentos, siempre el error con referencia
        // 1174495047) y su enlace se quita del menú, de las migas y del
        // buscador hasta que funcione. La ruta sigue existiendo por URL
        // directa para diagnosticarla.
      },
      // Resultado real de las tesis publicadas a 6 y 12 meses (acierto, error
      // mediano y muestra): la prueba de si Research acierta, por eso cuelga
      // de ese hub.
      { href: '/track-record', labelKey: 'nav.items.trackRecord', icon: History, hub: '/research' },
      // Ranking de recomendaciones del cerebro (UX-4/UX-5):
      // veredicto, puntuación, confianza como cobertura y
      // hueco principal por ticker. En el catálogo (migas y buscador)
      // y en el menú lateral, con hub /research.
      { href: '/recomendaciones', labelKey: 'nav.items.recomendaciones', icon: Sparkles, hub: '/research', descriptionKey: 'nav.descriptions.recomendaciones' },
    ],
  },
  {
    titleKey: 'nav.sections.senales',
    items: [
      { href: '/watchlist', labelKey: 'nav.items.watchlist', icon: Star, hub: '/watchlist' },
      { href: '/insider', labelKey: 'nav.items.insider', icon: Users, hub: '/discover', descriptionKey: 'nav.descriptions.insider' },
      { href: '/ownership', labelKey: 'nav.items.ownership', icon: Landmark, hub: '/discover', descriptionKey: 'nav.descriptions.ownership' },
      {
        href: '/inversores',
        labelKey: 'nav.items.inversores',
        icon: UsersRound,
        hub: '/discover',
        descriptionKey: 'nav.descriptions.inversores',
        children: [
          // Aprender solo vivia en el HubNav superior (eliminado
          // 2026-12-13); entra en el catalogo (migas y buscador) y como
          // hijo de Descubrir en el menu lateral.
          { href: '/inversores/aprender', labelKey: 'nav.items.aprender', icon: GraduationCap, hub: '/discover' },
        ],
      },
      // La campana de la cabecera es el acceso fijo y Alertas
      // tambien esta en el menu principal (A17). El catalogo conserva las
      // migas y el buscador.
      { href: '/alerts', labelKey: 'nav.items.alertas', icon: Bell, hub: '/alerts' },
      { href: '/propicks', labelKey: 'nav.items.propicks', icon: Lightbulb, hub: '/discover', descriptionKey: 'nav.descriptions.propicks' },
      // Auditoría de estrategias del laboratorio (page propia desde 2ef3152):
      // registrada para migas y buscador, como /portfolio/what-if.
      { href: '/propicks/estrategias', labelKey: 'nav.items.estrategias', icon: Compass, hub: '/discover' },
      // Oportunidades DCA (auditoría 7): la DCA no tenía entrada visible en
      // ningún sitio — /dca daba 404 y buscar «DCA» en la paleta solo
      // devolvía acciones. La vista vive dentro de /propicks (subvista
      // «oportunidades»); /dca es un redirect a esa vista (mismo patrón que
      // /portfolio/riesgo) y esta entrada la registra para migas y buscador.
      // Sin descriptionKey a propósito: no hay texto de tarjeta
      // para la DCA y la tarjeta de Descubrir queda para cuando exista una
      // clave i18n nueva (con en.compact.json).
      { href: '/dca', labelKey: 'nav.items.oportunidadesDca', icon: PiggyBank, hub: '/discover' },
      { href: '/temas', labelKey: 'nav.items.temas', icon: Layers, hub: '/discover', descriptionKey: 'nav.descriptions.temas' },
      { href: '/cuellos', labelKey: 'nav.items.cuellos', icon: Hourglass, hub: '/discover', descriptionKey: 'nav.descriptions.cuellos' },
      { href: '/macro-calendar', labelKey: 'nav.items.calendarioMacro', icon: Clock, hub: '/discover', descriptionKey: 'nav.descriptions.calendarioMacro' },
      { href: '/cripto', labelKey: 'nav.items.cripto', icon: Bitcoin, hub: '/discover', descriptionKey: 'nav.descriptions.cripto' },
    ],
  },
  {
    // Un solo destino: sin titulo de seccion visible (showsNavSectionTitle),
    // se acabo el duplicado «Mi plan»/«Plan» (quick win UX 3). Sin hub: /plan
    // es destino propio y NO enciende «Cartera» en la barra inferior
    // (auditorías 9/10/11); sectionForRoute devuelve null.
    titleKey: 'nav.sections.miPlan',
    items: [{ href: '/plan', labelKey: 'nav.items.plan', icon: Target, hub: null }],
  },
  {
    titleKey: 'nav.sections.sistema',
    // Destinos de apoyo, sin hub: no resaltan seccion, pero tienen migas,
    // buscador y entrada en el catalogo. /export solo se
    // enlazaba desde Ayuda (auditoria de flujo); /settings y /security se abren
    // desde el menu del avatar. Ninguno entra en el menu lateral (NAV_SECTIONS).
    items: [
      { href: '/help', labelKey: 'nav.items.ayuda', icon: CircleHelp, hub: null },
      { href: '/export', labelKey: 'nav.items.export', icon: Download, hub: null },
      // Cola de moderacion de comentarios: solo la abre el propietario por URL
      // (el backend da 403 al resto), sin entrada en el menu lateral.
      { href: '/moderacion', labelKey: 'nav.items.moderacion', icon: Flag, hub: null },
      { href: '/settings', labelKey: 'shell.user.settings', icon: Settings, hub: null },
      { href: '/security', labelKey: 'shell.user.security', icon: Shield, hub: null },
    ],
  },
];

/**
 * Barra inferior movil: 5 destinos, nada mas, en el orden del recorrido de
 * inversion (una sola historia en todas las superficies): Inicio (que ha
 * cambiado) -> Descubrir (ideas) -> Research (analizar y decidir) ->
 * Watchlist (seguir lo que aun no compras) -> Cartera (lo que ya tienes).
 * Antes Watchlist y Cartera iban antes que Research, al reves del recorrido.
 * El resto del arbol sigue en el menu lateral (icono de menu de la
 * cabecera) y cada destino principal enciende la etapa a la que pertenece
 * (isNavHubActive), para que en movil nunca haya una pantalla del recorrido
 * sin etapa activa.
 */
export const MOBILE_TAB_ITEMS: NavItem[] = [
  { href: '/inicio', labelKey: 'nav.items.inicio', icon: Home },
  { href: '/discover', labelKey: 'nav.items.discover', icon: Filter },
  { href: '/research', labelKey: 'nav.research', icon: FileSearch },
  { href: '/watchlist', labelKey: 'nav.items.watchlist', icon: Star },
  { href: '/portfolio', labelKey: 'nav.portfolio', icon: Briefcase },
];

/** Aplana el arbol a una lista de rutas, para buscar un href puntual. */
export function flattenNavItems(sections: NavSection[] = ROUTE_CATALOG): NavItem[] {
  return sections.flatMap((section) =>
    section.items.flatMap((item) => (item.children ? [item, ...item.children] : [item])),
  );
}

const menuItems = flattenNavItems(NAV_SECTIONS);
const subtreeOwners = menuItems.filter((item) => item.subtree);

/** Comparte el padre visible entre menú y migas; conserva la URL de cada ficha. */
export function navSubtreeOwner(pathname: string): NavItem | undefined {
  return subtreeOwners.find(({ subtree }) => subtree && (pathname === subtree || pathname.startsWith(subtree + '/')));
}

/**
 * Un href esta activo si es el destino del menu (principal o hijo) mas
 * largo que coincide con la ruta: en /portfolio/intelligence se enciende
 * «Inteligencia» y «Cartera» queda como rama, no como segundo activo; en
 * /propicks se enciende «ProPicks», no su hub «Descubrir». Sin destino del
 * menu que prefije la ruta (p. ej. /screeners, que redirige), manda el
 * hub del catalogo.
 */
export function isNavItemActive(pathname: string, href: string): boolean {
  if (href === '/') return pathname === '/';
  if (menuItems.some((item) => item.href === href)) {
    const owner = navSubtreeOwner(pathname);
    if (owner) return owner.href === href;
    const longest = menuItems
      .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
      .sort((a, b) => b.href.length - a.href.length)[0];
    if (longest) return longest.href === href;
    return sectionForRoute(pathname) === href;
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * Activo para la barra inferior movil (las 5 etapas del recorrido): ademas
 * del destino exacto, la etapa se enciende en todas sus paginas, hijas del
 * menu o destinos principales de esa etapa (/mercados y /propicks encienden
 * «Descubrir», /recomendaciones enciende «Research»,
 * /portfolio/intelligence enciende «Cartera»), porque en la barra no se ven
 * los hijos y el usuario tiene que saber en que etapa esta. Antes un
 * destino principal exacto vetaba su etapa y /propicks, /screener,
 * /insider y /recomendaciones no encendian ninguna pestaña en movil,
 * mientras sus paginas hijas si: la misma etapa, dos orientaciones. La
 * unica excepcion es otra pestaña exacta: /watchlist solo se enciende a si
 * misma, no a su hub de catalogo. /plan y /alerts siguen sin etapa a
 * proposito (destino propio y campana de cabecera que se enciende sola).
 * En el menu lateral no cambia nada: ahi solo se enciende el destino
 * exacto (isNavItemActive), sin segundo activo.
 */
export function isNavHubActive(pathname: string, href: string): boolean {
  if (isNavItemActive(pathname, href)) return true;
  if (MOBILE_TAB_ITEMS.some((item) => item.href === pathname)) return false;
  return sectionForRoute(pathname) === href;
}

/**
 * Coincidencia EXACTA de la ruta. `isNavItemActive` mantiene encendido el hub
 * cuando la pagina actual es una subruta; eso no convierte al hub en la pagina
 * (`aria-current="page"`). El menu usa esta funcion para decidir entre `page`
 * (destino exacto) y `true` (hub que contiene la pagina actual).
 */
export function isNavItemExact(pathname: string, href: string): boolean {
  return pathname === href;
}

/**
 * Hub de una ruta, derivado del ROUTE_CATALOG (una sola fuente): el hub es el
 * del href mas largo del catalogo que prefija la ruta. Asi /research/MSFT cae
 * en Research sin listas paralelas que
 * sincronizar a mano. Ruta fuera del catalogo (/security, landing) -> null.
 */
export function sectionForRoute(pathname: string): string | null {
  const anchor = flattenNavItems()
    .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0];
  if (anchor) return anchor.hub ?? null;
  // Subarbol con URL hermana (detalle de filtro guardado): hereda el hub
  // del destino visible que lo navega, sin lista de rutas paralela.
  const owner = navSubtreeOwner(pathname);
  if (!owner) return null;
  return flattenNavItems().find((item) => item.href === owner.href)?.hub ?? null;
}

/** Encabezado de seccion visible solo si la seccion aporta mas de un destino. */
export function showsNavSectionTitle(section: NavSection): boolean {
  return section.titleKey !== undefined && section.items.length > 1;
}

export const POPULAR_STOCK_SYMBOLS = [
  "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
  "JPM", "V", "JNJ", "UNH", "HD", "PG", "MA", "DIS",
  "NFLX", "ADBE", "CRM", "AMD", "INTC", "PYPL", "COST",
  "PEP", "KO", "NKE", "MCD", "WMT", "BA", "GS", "UBER"
] as const;

