/**
 * Ficha de empresa: UNA fila de tres pestañas (Resumen, Valoración y
 * finanzas, Datos y fuentes). Auditoría 5 (11-dic-2026, prioridad 9): las
 * seis pestañas (Resumen, Tesis, Finanzas, Valoración, Seguimiento, Fuentes)
 * se fusionan en tres; cada pestaña es una página y sus módulos son
 * secciones seguidas con título claro y ancla, nunca otra barra global
 * (decisión de Nico del 29-oct-2026, opción 1 de «Una fila, no tres menús»).
 *
 * COMPATIBILIDAD: los `?view=` antiguos siguen siendo URLs válidas.
 * `asView` acepta claves de módulo (`thesis`, `moat`...), claves de pestaña
 * (`valoracion`, `fuentes`...) y las claves de los grupos históricos
 * (Entender/Valorar/Seguir, resumen/numeros/fuentes/mas), además de las
 * claves de las tres pestañas retiradas (`tesis`, `finanzas`,
 * `seguimiento`), y devuelve el módulo de ENTRADA de la pestaña
 * correspondiente. `canonicalViewUrl` da la URL canónica de cada clave
 * antigua para que la página redirija una sola vez (una URL por contenido;
 * las subrutas antiguas redirigen a su ancla).
 *
 * Test funcional: scripts/research-views-guard.test.ts y
 * tests/unit/lib/research/research-views.test.ts.
 */
export const TABS = [
  { key: 'resumen', entry: 'overview' },
  { key: 'valoracion', entry: 'valuation' },
  { key: 'fuentes', entry: 'documents' },
] as const;

export type TabKey = (typeof TABS)[number]['key'];


/**
 * Módulos de la ficha. `tab` es la pestaña que lo contiene; `anchor` es el
 * id de su sección dentro de esa pestaña (los módulos de entrada no llevan:
 * abren la pestaña desde arriba). `path` recuerda la subruta histórica del
 * módulo: esa URL redirige a la sección (ver `subrouteRedirect`).
 */
export const MODULES = [
  { key: 'overview', tab: 'resumen' },
  { key: 'noticias', tab: 'fuentes', anchor: 'noticias' },
  { key: 'thesis', tab: 'resumen', anchor: 'tesis-actual' },
  { key: 'financials', tab: 'valoracion', anchor: 'financieros' },
  { key: 'terminal', tab: 'valoracion', anchor: 'terminal', path: 'financial-terminal' },
  { key: 'capital', tab: 'valoracion', anchor: 'dilucion', path: 'share-capital' },
  { key: 'valuation', tab: 'valoracion' },
  { key: 'model', tab: 'valoracion', anchor: 'modelo' },
  { key: 'supuestos', tab: 'valoracion', anchor: 'supuestos', path: 'driver-assumptions' },
  { key: 'market-opportunity', tab: 'resumen', anchor: 'oportunidad' },
  { key: 'peers', tab: 'resumen', anchor: 'comparables' },
  { key: 'moat', tab: 'resumen', anchor: 'foso' },
  { key: 'changes', tab: 'fuentes', anchor: 'cambios' },
  { key: 'holders', tab: 'fuentes', anchor: 'superinversores' },
  { key: 'insiders', tab: 'fuentes', anchor: 'insiders' },
  { key: 'politicos', tab: 'fuentes', anchor: 'politicos' },
  { key: 'directiva', tab: 'fuentes', anchor: 'directiva', path: 'management-credibility' },
  { key: 'lecciones', tab: 'fuentes', anchor: 'lecciones', path: 'decision-lessons' },
  { key: 'documents', tab: 'fuentes' },
  { key: 'sources', tab: 'fuentes', anchor: 'fuentes' },
  { key: 'chat', tab: 'fuentes', anchor: 'chat' },
] as const;

export type View = (typeof MODULES)[number]['key'];

type Module = (typeof MODULES)[number];

const moduleByKey = new Map<string, Module>(MODULES.map((module) => [module.key, module]));
const tabByKey = new Map<string, (typeof TABS)[number]>(TABS.map((tab) => [tab.key, tab]));

/**
 * URLs antiguas: claves de los grupos previos (resumen/numeros/fuentes/mas
 * y los 3 pasos Entender/Valorar/Seguir) y alias sueltos. Map, no objeto
 * llano: un lookup por string sobre un Record hereda del prototipo
 * (`?view=constructor` devolvería `Object` truthy y se colaría como View).
 * `Map.get` es inmune (auditoría #1073).
 */
const LEGACY_GROUP_ENTRIES = new Map<string, View>([
  ['resumen', 'overview'],
  // Era «3 pestañas + Más» (antes del 29-oct-2026).
  ['numeros', 'financials'],
  ['mas', 'changes'],
  ['entender', 'overview'],
  ['valorar', 'model'],
  ['seguir', 'changes'],
  ['financieros', 'financials'],
  ['modelo', 'model'],
  ['evidencia', 'documents'],
  // Las tres pestañas retiradas por la auditoría 5 (11-dic-2026): `tesis`,
  // `finanzas` y `seguimiento` ya no son claves de pestaña canónicas, pero
  // siguen abriendo la pestaña que contiene su módulo de entrada.
  ['tesis', 'thesis'],
  ['finanzas', 'financials'],
  ['seguimiento', 'changes'],
]);

function entryOfTab(tab: TabKey): View {
  return tabByKey.get(tab)!.entry;
}

/** Pestaña que contiene una vista (módulo de entrada incluido). */
export function tabOfView(view: View): TabKey {
  return moduleByKey.get(view)?.tab ?? 'resumen';
}

/**
 * Vista activa de la ficha: acepta clave de módulo (`?view=moat`), de
 * pestaña (`?view=valoracion`) o de grupo histórico (`?view=numeros`) y
 * devuelve el módulo de ENTRADA de la pestaña correspondiente. Lo
 * desconocido cae en la vista general, como siempre.
 */
export function asView(value: string | undefined): View {
  const mod = value ? moduleByKey.get(value) : undefined;
  if (mod) return entryOfTab(mod.tab);
  const tab = value ? tabByKey.get(value) : undefined;
  if (tab) return tab.entry;
  const legacy = value ? LEGACY_GROUP_ENTRIES.get(value) : undefined;
  if (legacy) return entryOfTab(tabOfView(legacy));
  return 'overview';
}

/**
 * Los bloques de analistas/historial/DCA solo se renderizan en Valoración
 * (sección #analistas): fuera de la cabecera compartida para no empujar el
 * contenido propio de Resumen, Tesis o Finanzas hacia abajo en móvil.
 */
export function showAnalystBlocks(view: View): boolean {
  return view === 'valuation';
}

/**
 * Ancla de la sección pedida por una clave de módulo (`moat` -> `foso`).
 * Los módulos de entrada y las claves de pestaña/grupo no llevan ancla.
 */
export function viewAnchor(value: string | undefined): string | undefined {
  const mod = value ? moduleByKey.get(value) : undefined;
  return mod && 'anchor' in mod ? mod.anchor : undefined;
}

/** URL canónica de una pestaña: el Resumen es la ficha desnuda, sin `?view=`. */
export function tabHref(ticker: string, tab: TabKey): string {
  const base = `/research/${encodeURIComponent(ticker)}`;
  return tab === 'resumen' ? base : `${base}?view=${tab}`;
}

/** URL canónica de un módulo: la de su pestaña, con ancla si es sección. */
export function moduleHref(ticker: string, module: Module): string {
  const href = tabHref(ticker, module.tab);
  return 'anchor' in module ? `${href}#${module.anchor}` : href;
}

/**
 * URL canónica para una clave `?view=` recibida, o null si la URL ya es
 * canónica (sin parámetro, clave de pestaña, `overview`) o la clave es
 * desconocida (cae en la vista general sin redirect, como siempre).
 */
export function canonicalViewUrl(ticker: string, requested: string | undefined): string | null {
  if (!requested) return null;
  const mod = moduleByKey.get(requested);
  // Las claves de módulo nunca son canónicas (`?view=moat` -> su pestaña con
  // ancla; `?view=overview` -> la ficha desnuda): ninguna coincide con las
  // claves de pestaña, así que siempre hay URL mejor.
  if (mod) return moduleHref(ticker, mod);
  if (tabByKey.has(requested)) return null;
  const legacy = LEGACY_GROUP_ENTRIES.get(requested);
  if (legacy) return moduleHref(ticker, moduleByKey.get(legacy)!);
  return null;
}

const LEGACY_SECTION_FALLBACKS = new Set(['tesis-actual', 'financieros', 'cambios', 'chat']);

/** Solo las secciones migradas aceptan un destino por defecto en la URL. */
export function legacySectionFallback(value: string | null): string | null {
  return value && LEGACY_SECTION_FALLBACKS.has(value) ? value : null;
}

/**
 * Redirección 307 de las URLs históricas de la ficha (`?view=thesis`,
 * `/research/T/share-capital`...), aplicada por `middleware.ts` ANTES de
 * renderizar. No puede vivir en `page.tsx`: allí `redirect()` se lanza con la
 * carcasa de `loading.tsx` ya enviada y React degrada la redirección a
 * cliente («Switched to client rendering because the server rendering
 * errored: NEXT_REDIRECT»); sin JS, o con los chunks aún en vuelo, la ficha
 * se queda en «Cargando…» para siempre (medido 30-oct-2026, run CI 11603,
 * e2e/research-controls-hydration.spec.ts con `?view=thesis`).
 *
 * Conserva los demás parámetros (`?chat=`, `?pagina=`) como hacía la página;
 * la subruta del terminal conserva solo sus controles (metrics/years/
 * periodicity), la misma lista que aplicaba la página retirada.
 */
export function legacyResearchRedirect(pathname: string, search: string): string | null {
  const match = /^\/research\/([^/]+?)(?:\/([^/]+))?\/?$/.exec(pathname);
  if (!match) return null;
  // Static research routes are not company tickers.
  if (['assistant', 'news', 'sources'].includes(match[1])) return null;
  let ticker: string;
  try {
    ticker = decodeURIComponent(match[1]);
  } catch {
    // `%` mal formado (p. ej. /research/%E0): sin redirección; Next responde
    // 400 como antes, en vez de un 500 por URIError dentro del middleware.
    return null;
  }
  const subroute = match[2];
  const params = new URLSearchParams(search);
  // Clase de acción con barra sin codificar (/research/BRK/B): la barra
  // parte el ticker en dos segmentos y ninguna subruta de módulo es una
  // sola letra de clase, así que es el alias NYSE del ticker con punto
  // (BRK.B), misma ficha que BRK-B. Se redirige en middleware, antes de
  // renderizar; la forma codificada (BRK%2FB) la resuelve la ficha vía
  // canonicalRedirectTicker contra lo que resuelva el backend.
  if (subroute !== undefined && /^[A-Za-z0-9]{1,5}$/.test(ticker) && /^[ABab]$/.test(subroute)) {
    const canonical = `${ticker.toUpperCase()}.${subroute.toUpperCase()}`;
    return `/research/${encodeURIComponent(canonical)}${params.size ? `?${params.toString()}` : ''}`;
  }
  if (subroute !== undefined) {
    const target = subrouteRedirect(ticker, subroute);
    if (!target) return null;
    if (subroute !== 'financial-terminal') return target;
    const kept = new URLSearchParams();
    for (const key of ['metrics', 'years', 'periodicity']) {
      const value = params.get(key);
      if (value !== null) kept.set(key, value);
    }
    const hashAt = target.indexOf('#');
    const base = hashAt >= 0 ? target.slice(0, hashAt) : target;
    const hash = hashAt >= 0 ? target.slice(hashAt) : '';
    const glue = base.includes('?') ? '&' : '?';
    return `${base}${kept.size ? `${glue}${kept.toString()}` : ''}${hash}`;
  }
  const canonical = canonicalViewUrl(ticker, params.get('view') ?? undefined);
  if (!canonical) return null;
  // Misma recomposición que aplicaba page.tsx: `view` primero, resto igual.
  const hashAt = canonical.indexOf('#');
  const defaultSection = hashAt >= 0 ? legacySectionFallback(canonical.slice(hashAt + 1)) : null;
  // El fragmento nunca llega al servidor. Si enviáramos uno en Location,
  // sobreescribiríamos #thesis-change-… o #diario-decisiones de enlaces guardados.
  // Sin fragmento de redirect, el navegador hereda el original y el cliente
  // usa section solo si no lo había.
  const hash = hashAt >= 0 && !defaultSection ? canonical.slice(hashAt) : '';
  const withoutHash = hashAt >= 0 ? canonical.slice(0, hashAt) : canonical;
  const [pathnamePart, viewPart] = withoutHash.split('?view=');
  const rebuilt = new URLSearchParams();
  if (viewPart) rebuilt.set('view', viewPart);
  for (const [key, value] of params) {
    if (key !== 'view' && (!defaultSection || key !== 'section')) rebuilt.set(key, value);
  }
  if (defaultSection) rebuilt.set('section', defaultSection);
  return `${pathnamePart}${rebuilt.size ? `?${rebuilt.toString()}` : ''}${hash}`;
}

/**
 * Destino de una subruta histórica de la ficha (`/research/T/share-capital`)
 * dentro de su pestaña, o null si la subruta no era un módulo de la ficha.
 */
export function subrouteRedirect(ticker: string, subroute: string): string | null {
  const mod = MODULES.find((item) => 'path' in item && item.path === subroute);
  return mod ? moduleHref(ticker, mod) : null;
}
