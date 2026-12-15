/**
 * Constantes centralizadas del proyecto
 * Reemplaza magic numbers y strings hardcodeados
 */

import {
  Activity,
  ArrowLeftRight,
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
  TestTubes,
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
  MailOpen,
  MessagesSquare,
  Newspaper,
  PiggyBank,
  Receipt,
  Scale,
  ScrollText,
  Search,
  Sunrise,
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
  /** Etiqueta corta para la barra inferior movil (celdas de ~64-72 px):
   *  «Investigacion» se truncaba con ellipsis; el nombre completo sigue
   *  en labelKey para aria-label, lateral y migas. */
  shortLabelKey?: TranslationKey;
  icon: LucideIcon;
  /**
   * Hub primario (una de las entradas de NAV_SECTIONS) al que pertenece la
   * ruta: decide el resaltado del menu lateral y las migas. La navegacion
   * es unica (lateral en escritorio, cajon en movil): no hay subnav
   * superior, que duplicaba el menu (queja de Nico, 2026-12-13).
   * `null` = sin hub (destinos de apoyo como /help): no se resalta nada.
   * Invariante (test hub-catalogo-coherencia): el hub de un destino del
   * catálogo es uno de los siete hubs del menú o `null`, y el de cada
   * hijo del menú es su hub padre — si no, acordeón, barra inferior y
   * migas cuentan historias distintas de dónde estás.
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
  /**
   * Alias adicionales solo para el buscador, cuando el destino se busca por
   * más de un nombre: Biblioteca es «Tesis» y también «Notas» (las notas
   * personales viven ahí). Se suman a `searchAliasKey`.
   */
  searchAliasKeys?: TranslationKey[];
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
    // Navegación principal por hubs (2026-12-14): siete destinos de
    // primer nivel —Inicio, Cartera, Explorar, Mercados, Investigación,
    // Estrategia y Comunidad— en vez de tres secciones tituladas (Principal/Análisis/
    // Señales) con 11 destinos planos. Sin título de sección: los hubs se
    // leen solos y el título era ruido. Los destinos de antes siguen
    // todos en el menú, ahora como hijos de su hub, y el lateral los
    // muestra en acordeón (solo el hub abierto despliega hijos: nada de
    // 30+ destinos planos). Única salida: la cuenta demo
    // (/paper-trading) ya no vive en el lateral —duplicaba el menú del
    // avatar— y sigue en el catálogo (migas/buscador) y en ProPicks. Comunidad es el séptimo hub desde que existe su
    // ruta real /comunidad (foro por cotizada agregado desde la
    // watchlist + salto por ticker); antes quedaba fuera a propósito
    // porque solo había foro por ficha y enlazarla a otra cosa sería
    // prometer una sección que no existe (ver
    // docs/UX_NAVEGACION_PRINCIPAL_CHECKLIST.md).
    items: [
      { href: '/inicio', labelKey: 'nav.items.inicio', icon: Home },
      {
        href: '/portfolio',
        labelKey: 'nav.portfolio',
        icon: Briefcase,
        children: [
          { href: '/portfolio/intelligence', labelKey: 'nav.items.inteligencia', icon: Brain },
          { href: '/risk', labelKey: 'nav.items.exposiciones', icon: Gauge },
          { href: '/taxes', labelKey: 'nav.items.impuestos', icon: Receipt },
          { href: '/calendar', labelKey: 'nav.items.calendario', icon: CalendarDays },
          { href: '/corporate-actions', labelKey: 'nav.items.accionesCorp', icon: Building2 },
          { href: '/portfolio/stress', labelKey: 'nav.items.estresHistorico', icon: Activity },
          { href: '/portfolio/what-if', labelKey: 'nav.items.whatIf', icon: FlaskConical },
          // Laboratorio P13: gemelo, informe mensual, radar, diario y biblioteca.
          { href: '/portfolio/laboratorio', labelKey: 'nav.items.laboratorio', icon: TestTubes },
          // Alertas: trabajo diario sobre la cartera; la campana de la
          // cabecera se queda como acceso global.
          { href: '/alerts', labelKey: 'nav.items.alertas', icon: Bell },
        ],
      },
      {
        // Explorar (antes «Descubrir»): encontrar empresas e ideas.
        href: '/discover',
        labelKey: 'nav.items.discover',
        icon: Filter,
        children: [
          { href: '/screener', labelKey: 'nav.screener', icon: LineChart, subtree: '/screeners' },
          { href: '/propicks', labelKey: 'nav.items.propicks', icon: Lightbulb },
          { href: '/insider', labelKey: 'nav.items.insider', icon: Users },
          { href: '/watchlist', labelKey: 'nav.items.watchlist', icon: Star },
          { href: '/ownership', labelKey: 'nav.items.ownership', icon: Landmark },
          { href: '/temas', labelKey: 'nav.items.temas', icon: Layers },
          { href: '/cuellos', labelKey: 'nav.items.cuellos', icon: Hourglass },
        ],
      },
      {
        // Mercados (antes «Panorama de mercado», hijo de Descubrir):
        // destino propio, como pide su uso diario.
        href: '/mercados',
        labelKey: 'nav.items.panoramaMercado',
        icon: Globe,
        children: [
          // Hoy y Resúmenes de sesión: encendidas por defecto
          // (PULSO_HOY_ENABLED / RESUMENES_SESION_ENABLED, apagado de
          // emergencia =0); sin entrada aquí solo se llegaba por URL.
          // Etiqueta = título de la página (markets.*.metaTitle), como
          // /search usa search.title: sin claves nav.* duplicadas.
          { href: '/hoy', labelKey: 'markets.hoy.metaTitle', icon: Sunrise },
          { href: '/resumenes', labelKey: 'markets.resumenes.metaTitle', icon: ScrollText },
          { href: '/macro-calendar', labelKey: 'nav.items.calendarioMacro', icon: Clock },
          { href: '/cripto', labelKey: 'nav.items.cripto', icon: Bitcoin },
        ],
      },
      {
        // Investigación (antes «Research» en la interfaz en español).
        // Biblioteca vuelve al lateral como hija de este hub (orden de
        // Nicolás, 2026-12-14; revierte su salida del menú de 2026-12-12).
        href: '/research',
        labelKey: 'nav.research',
        icon: FileSearch,
        children: [
          { href: '/research/news', labelKey: 'nav.items.noticias', icon: Newspaper },
          { href: '/recomendaciones', labelKey: 'nav.items.recomendaciones', icon: Sparkles },
          { href: '/track-record', labelKey: 'nav.items.trackRecord', icon: History },
          // El Grafo (/knowledge-graph) se enlaza solo desde las pestañas
          // de Biblioteca (A22) y no entra en el catálogo/paleta; como
          // subárbol de Biblioteca, el acordeón abre Investigación, las
          // migas y la barra inferior cuentan dónde estás en vez de
          // dejar la pantalla huérfana (solo «Inicio»).
          { href: '/knowledge', labelKey: 'nav.items.knowledge', icon: BookOpen, subtree: '/knowledge-graph' },
        ],
      },
      {
        // Estrategia: el laboratorio de estrategias como hub, con el plan
        // de inversión y las oportunidades DCA debajo.
        href: '/propicks/estrategias',
        labelKey: 'nav.items.estrategias',
        icon: Compass,
        children: [
          { href: '/plan', labelKey: 'nav.items.plan', icon: Target },
          { href: '/dca', labelKey: 'nav.items.oportunidadesDca', icon: PiggyBank },
        ],
      },
      {
        // Comunidad: foros por cotizada (cada foro vive en su ficha y el
        // hub los agrega), inversores, cartas y aprender.
        href: '/comunidad',
        labelKey: 'nav.items.comunidad',
        icon: MessagesSquare,
        children: [
          { href: '/inversores', labelKey: 'nav.items.inversores', icon: UsersRound },
          { href: '/inversores/cartas', labelKey: 'nav.items.cartas', icon: MailOpen },
          { href: '/inversores/aprender', labelKey: 'nav.items.aprender', icon: GraduationCap, subtree: '/inversores/conceptos' },
        ],
      },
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
      { href: '/portfolio', labelKey: 'nav.items.resumen', icon: Briefcase, hub: '/portfolio', searchAliasKey: 'nav.portfolio' },
      // Operaciones del buscador global (P2.3): la pestaña de movimientos
      // de Cartera, encontrable como «operaciones» sin menú nuevo.
      { href: '/portfolio?tab=movimientos', labelKey: 'nav.items.operaciones', icon: ArrowLeftRight, hub: '/portfolio' },
      { href: '/portfolio/intelligence', labelKey: 'nav.items.inteligencia', icon: Brain, hub: '/portfolio' },
      { href: '/risk', labelKey: 'nav.items.exposiciones', icon: Gauge, hub: '/portfolio' },
      { href: '/taxes', labelKey: 'nav.items.impuestos', icon: Receipt, hub: '/portfolio' },
      { href: '/corporate-actions', labelKey: 'nav.items.accionesCorp', icon: Building2, hub: '/portfolio' },
      { href: '/calendar', labelKey: 'nav.items.calendario', icon: CalendarDays, hub: '/portfolio' },
      { href: '/portfolio/stress', labelKey: 'nav.items.estresHistorico', icon: Activity, hub: '/portfolio' },
      // What-if catalogada como sus hermanas de riesgo para buscador y migas.
      { href: '/portfolio/what-if', labelKey: 'nav.items.whatIf', icon: FlaskConical, hub: '/portfolio' },
      { href: '/portfolio/laboratorio', labelKey: 'nav.items.laboratorio', icon: TestTubes, hub: '/portfolio', searchAliasKey: 'portfolio.laboratorio.diarioTitle' },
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
        hub: '/mercados',
        descriptionKey: 'nav.descriptions.panoramaMercado',
      },
      {
        href: '/knowledge',
        labelKey: 'nav.items.knowledge',
        icon: BookOpen,
        hub: '/research',
        // «Tesis» es como se busca el archivo de tesis/documentos: sin alias
        // la paleta solo devolvía empresas homónimas y ninguna sección.
        // «Notas» igual: las notas personales viven en Biblioteca y sin
        // alias la paleta ofrecía abrir la ficha del pseudo-símbolo NOTAS.
        searchAliasKey: 'nav.subroutes.tesis',
        searchAliasKeys: ['knowledge.documentTypes.personalNote'],
        // Sin hijo /knowledge-graph en el catálogo: el Grafo se re-enlazó
        // en A22 solo desde las pestañas de Biblioteca (KnowledgeHubTabs)
        // y no se duplica en menú ni buscador. La coherencia de hub,
        // migas y barra inferior la da el `subtree` de Biblioteca en
        // NAV_SECTIONS, no una entrada aquí.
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
      // Comparador persistente: se alimenta desde el buscador global
      // (balanza por fila, favoritos con estrella, recientes) y la bandeja
      // del shell; en el catálogo para migas y buscador, sin menú nuevo.
      { href: '/comparador', labelKey: 'nav.items.comparador', icon: Scale, hub: '/research', descriptionKey: 'nav.descriptions.comparador' },
      // Búsqueda universal de documentos/evidencia: página real enlazada
      // desde Biblioteca, ficha y paleta, pero fuera del catálogo dejaba
      // la barra inferior sin activo, el acordeón cerrado y las migas en
      // solo «Inicio». Cuelga de Investigación, como Biblioteca.
      { href: '/search', labelKey: 'search.title', icon: Search, hub: '/research', descriptionKey: 'search.metadataDescription' },
    ],
  },
  {
    titleKey: 'nav.sections.senales',
    items: [
      { href: '/watchlist', labelKey: 'nav.items.watchlist', icon: Star, hub: '/discover', descriptionKey: 'nav.descriptions.watchlist' },
      { href: '/insider', labelKey: 'nav.items.insider', icon: Users, hub: '/discover', descriptionKey: 'nav.descriptions.insider' },
      { href: '/ownership', labelKey: 'nav.items.ownership', icon: Landmark, hub: '/discover', descriptionKey: 'nav.descriptions.ownership' },
      {
        href: '/inversores',
        labelKey: 'nav.items.inversores',
        icon: UsersRound,
        hub: '/comunidad',
        descriptionKey: 'nav.descriptions.inversores',
        children: [
          // Aprender solo vivia en el HubNav superior (eliminado
          // 2026-12-13); entra en el catalogo (migas y buscador) y como
          // hijo de Descubrir en el menu lateral.
          { href: '/inversores/aprender', labelKey: 'nav.items.aprender', icon: GraduationCap, hub: '/comunidad' },
          { href: '/inversores/cartas', labelKey: 'nav.items.cartas', icon: MailOpen, hub: '/comunidad' },
        ],
      },
      // La campana de la cabecera es el acceso fijo y Alertas
      // tambien esta en el menu principal (A17). El catalogo conserva las
      // migas y el buscador.
      { href: '/alerts', labelKey: 'nav.items.alertas', icon: Bell, hub: '/portfolio' },
      { href: '/propicks', labelKey: 'nav.items.propicks', icon: Lightbulb, hub: '/discover', descriptionKey: 'nav.descriptions.propicks' },
      // Auditoría de estrategias del laboratorio (page propia desde 2ef3152):
      // registrada para migas y buscador, como /portfolio/what-if. Los
      // objetivos financieros viven en esta página (antes en Comunidad):
      // el alias hace que buscar «objetivos» llegue a Estrategia.
      { href: '/propicks/estrategias', labelKey: 'nav.items.estrategias', icon: Compass, hub: '/propicks/estrategias', searchAliasKey: 'research.goals.title' },
      // Oportunidades DCA (auditoría 7): la DCA no tenía entrada visible en
      // ningún sitio — /dca daba 404 y buscar «DCA» en la paleta solo
      // devolvía acciones. La vista vive dentro de /propicks (subvista
      // «oportunidades»); /dca es un redirect a esa vista (mismo patrón que
      // /portfolio/riesgo) y esta entrada la registra para migas y buscador.
      // Sin descriptionKey a propósito: no hay texto de tarjeta
      // para la DCA y la tarjeta de Descubrir queda para cuando exista una
      // clave i18n nueva (con en.compact.json).
      { href: '/dca', labelKey: 'nav.items.oportunidadesDca', icon: PiggyBank, hub: '/propicks/estrategias' },
      { href: '/temas', labelKey: 'nav.items.temas', icon: Layers, hub: '/discover', descriptionKey: 'nav.descriptions.temas' },
      { href: '/cuellos', labelKey: 'nav.items.cuellos', icon: Hourglass, hub: '/discover', descriptionKey: 'nav.descriptions.cuellos' },
      { href: '/hoy', labelKey: 'markets.hoy.metaTitle', icon: Sunrise, hub: '/mercados', descriptionKey: 'markets.hoy.metaDescription' },
      { href: '/resumenes', labelKey: 'markets.resumenes.metaTitle', icon: ScrollText, hub: '/mercados', descriptionKey: 'markets.resumenes.metaDescription' },
      { href: '/macro-calendar', labelKey: 'nav.items.calendarioMacro', icon: Clock, hub: '/mercados', descriptionKey: 'nav.descriptions.calendarioMacro' },
      { href: '/cripto', labelKey: 'nav.items.cripto', icon: Bitcoin, hub: '/mercados', descriptionKey: 'nav.descriptions.cripto' },
    ],
  },
  {
    // Comunidad: hub propio (septimo destino principal). En el catalogo
    // para migas y buscador; su hub es ella misma, como /inicio.
    titleKey: 'nav.sections.principal',
    items: [
      // Alias «Foro»: es como se busca el debate por cotizada que agrega
      // este hub; la etiqueta del menú sigue siendo Comunidad.
      { href: '/comunidad', labelKey: 'nav.items.comunidad', icon: MessagesSquare, hub: '/comunidad', descriptionKey: 'nav.descriptions.comunidad', searchAliasKey: 'nav.subroutes.foro' },
    ],
  },
  {
    // Un solo destino: sin titulo de seccion visible (showsNavSectionTitle),
    // se acabo el duplicado «Mi plan»/«Plan» (quick win UX 3). Sin hub: /plan
    // es destino propio y NO enciende «Cartera» en la barra inferior
    // (auditorías 9/10/11); sectionForRoute devuelve null.
    titleKey: 'nav.sections.miPlan',
    items: [{ href: '/plan', labelKey: 'nav.items.plan', icon: Target, hub: '/propicks/estrategias' }],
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
 * inversion: Inicio -> Explorar (ideas) -> Investigacion (analizar/decidir)
 * -> Watchlist (seguir) -> Cartera (lo que tienes). El resto del arbol sigue
 * en el menu lateral (icono de menu de la cabecera).
 */
export const MOBILE_TAB_ITEMS: NavItem[] = [
  { href: '/inicio', labelKey: 'nav.items.inicio', icon: Home },
  { href: '/discover', labelKey: 'nav.items.discover', icon: Filter },
  { href: '/research', labelKey: 'nav.research', shortLabelKey: 'nav.researchShort', icon: FileSearch },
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
/**
 * Destinos del menú que viven como pestaña de otra ruta: «Oportunidades
 * DCA» (/dca, hijo de Estrategia) redirige a /propicks?tab=oportunidades.
 * Sin mirar la query, el lateral encendía «ProPicks» (Explorar) y abría
 * ese hub: la pestaña activa era la errónea para quien venía de DCA.
 */
export function navAliasHref(
  pathname: string,
  search?: string | URLSearchParams | null,
): string | null {
  if (pathname !== '/propicks' || !search) return null;
  const params = typeof search === 'string' ? new URLSearchParams(search) : search;
  const tabs = params.getAll('tab');
  return tabs.length === 1 && tabs[0] === 'oportunidades' ? '/dca' : null;
}

export function isNavItemActive(
  pathname: string,
  href: string,
  search?: string | URLSearchParams | null,
): boolean {
  if (href === '/') return pathname === '/';
  const alias = navAliasHref(pathname, search);
  if (alias) return alias === href;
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
 * Activo para la barra inferior movil (5 pestañas): ademas del destino
 * exacto, la pestaña se enciende en las paginas de su hub
 * (/portfolio/intelligence enciende «Cartera»), porque ahi no se ven los
 * hijos. Otra pestaña inferior exacta no enciende esta.
 *
 * Los hubs sin pestaña propia (Mercados, Estrategia, Comunidad) NO
 * encienden ninguna: antes Comunidad encendia «Explorar» y Estrategia
 * «Cartera», un activo falso que decia estar en otra seccion. Sin activo
 * es honesto; el hub se lee en el titulo y en el menu. Lo mismo para
 * destinos de apoyo (/help, /settings).
 */
export function isNavHubActive(pathname: string, href: string): boolean {
  // Alertas tiene acceso propio en la cabecera (la campana, que sí se marca
  // activa) y destino propio en el menú: en la barra inferior no debe
  // encender «Cartera» solo por colgar de su hub en el lateral. Sin pestaña
  // activa es honesto, como en Comunidad o Estrategia.
  if (pathname === '/alerts' || pathname.startsWith('/alerts/')) return false;
  // Biblioteca (y su Grafo) es destino propio con pestaña en el lateral:
  // encender «Investigación» en la barra inferior decía estar en otra
  // pantalla. Sin pestaña activa es honesto, como en Alertas; el lateral
  // sigue marcando Biblioteca exacta e Investigación como rama.
  if (pathname === '/knowledge' || pathname.startsWith('/knowledge/')
    || pathname === '/knowledge-graph' || pathname.startsWith('/knowledge-graph/')) return false;
  if (isNavItemActive(pathname, href)) return true;
  // Solo suprime el hub si la ruta es otra pestaña inferior exacta
  // (/watchlist no enciende «Explorar», su hub de catalogo).
  if (MOBILE_TAB_ITEMS.some((item) => item.href === pathname)) return false;
  return sectionForRoute(pathname) === href;
}

/**
 * Hub de primer nivel (uno de los siete de NAV_SECTIONS) que contiene la
 * ruta: es el que el acordeón lateral abre por defecto. Se deriva del
 * árbol del menú (hijo -> su hub; subárbol con URL hermana -> hub del
 * destino que lo navega) y, para rutas fuera del menú pero catalogadas
 * (/comparador, /paper-trading), del hub del catálogo si es un hub del
 * menú. Ruta de apoyo (/help, /settings) -> null: acordeón cerrado,
 * solo los siete hubs.
 */
export function navHubForPathname(
  pathname: string,
  search?: string | URLSearchParams | null,
): string | null {
  const hubs = NAV_SECTIONS.flatMap((section) => section.items);
  const owner = navSubtreeOwner(pathname);
  const anchorHref = navAliasHref(pathname, search) ?? owner?.href ?? menuItems
    .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0]?.href;
  if (anchorHref) {
    const hub = hubs.find((item) => item.href === anchorHref
      || (item.children ?? []).some((child) => child.href === anchorHref));
    if (hub) return hub.href;
  }
  const section = sectionForRoute(pathname);
  return section !== null && hubs.some((item) => item.href === section) ? section : null;
}

/**
 * Coincidencia EXACTA de la ruta. `isNavItemActive` mantiene encendido el hub
 * cuando la pagina actual es una subruta; eso no convierte al hub en la pagina
 * (`aria-current="page"`). El menu usa esta funcion para decidir entre `page`
 * (destino exacto) y `true` (hub que contiene la pagina actual).
 */
export function isNavItemExact(
  pathname: string,
  href: string,
  search?: string | URLSearchParams | null,
): boolean {
  return pathname === href || navAliasHref(pathname, search) === href;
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
  // Subarbol con URL hermana (detalle de filtro guardado /screeners/[id]):
  // hereda el hub del destino visible que lo navega, sin lista paralela.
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

