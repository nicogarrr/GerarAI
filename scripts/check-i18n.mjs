/**
 * Guard de i18n. Fallo rapido y sin dependencias para tres regresiones concretas:
 *
 *  1. Una clave de `t()` que ya no existe en los diccionarios de
 *     lib/i18n/messages/es/. En produccion
 *     `t()` devuelve la propia clave, asi que el usuario veria literalmente
 *     "common.states.empty" en pantalla.
 *  2. Un literal funcional en ingles reintroducido en app/ o components/. La
 *     app es es-ES y en el repo ya se colaron paginas enteras en ingles
 *     (app/(root)/screeners/[screenId]/page.tsx era un unico literal de 16
 *     lineas) y el boton de cerrar de todos los modales decia "Close".
 *  3. Claves huerfanas: en el diccionario pero sin ningun `t()` que las use.
 *     En produccion son copy que nadie pinta (y que nadie revisa cuando
 *     cambia la interfaz). Solo se falla si la huerfana es NUEVA: las ya
 *     conocidas estan listadas con su motivo y la lista no puede crecer sola.
 *
 * Solo se inspecciona TEXTO VISIBLE: el contenido de los literales de cadena y
 * los text nodes de JSX. Los identificadores (`isSubmitting`), los nombres de
 * funcion (`getMoatQualityScore`), los valores de atributo (`type="submit"`) y
 * las claves del backend no se tocan, porque ahi el ingles es legitimo.
 *
 * Uso: node scripts/check-i18n.mjs
 */

import { existsSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join, extname } from "node:path";
import { compactEnglishError } from "./i18n-compact-en.mjs";

const ROOT = process.cwd();
const es = {};
for (const area of readdirSync(join(ROOT, "lib/i18n/messages/es"))) {
  if (area.endsWith(".json")) es[area.slice(0, -5)] = JSON.parse(readFileSync(join(ROOT, "lib/i18n/messages/es", area), "utf8"));
}

/* ------------------------------------------------------------------ *
 * 1. Claves de t() que no existen
 * ------------------------------------------------------------------ */

const keyPaths = (node, prefix = "") => {
  if (node === null || typeof node !== "object" || Array.isArray(node)) return [prefix];
  return Object.entries(node).flatMap(([key, value]) =>
    keyPaths(value, prefix ? `${prefix}.${key}` : key),
  );
};

const validKeys = new Set(keyPaths(es));
// Paridad ES/EN ESTRICTA (oleada 2, equipo ingles): toda area ES exige su
// fichero EN con las mismas claves hoja y los mismos placeholders. Ya no hay
// exencion de "area vacia = pendiente": las 46 areas estan traducidas
// (10.389/10.389 claves en main 753d707d) y un area vaciada o una clave
// nueva sin traducir debe fallar aqui, no pintar espanol en la UI inglesa.
// Tambien falla una traduccion EN identica al ES con pinta de espanol sin
// traducir (acentos o palabras espanolas), salvo nombres propios y el
// nombre del idioma en su propio idioma.
const UNTRANSLATED_ALLOW = new Set([
  'settings.language.optionEs', // "Espanol" se muestra en su propio idioma.
]);
const SPANISH_LIKE = /[áéíóúñ¿¡]|\b(de|la|el|los|las|para|con|sin|una|del|valor|cartera|datos|precio|fecha)\b/i;
const parityErrors = [];
const untranslatedErrors = [];
const leaves = (node, prefix = '') => Object.entries(node ?? {}).flatMap(([k, v]) => {
  const path = prefix ? `${prefix}.${k}` : k;
  return typeof v === 'string' ? [[path, v]] : leaves(v, path);
});
for (const area of Object.keys(es)) {
  const enPath = join(ROOT, 'lib/i18n/messages/en', `${area}.json`);
  if (!existsSync(enPath)) { parityErrors.push(`${area} (falta lib/i18n/messages/en/${area}.json)`); continue; }
  const en = JSON.parse(readFileSync(enPath, 'utf8'));
  const expected = new Map(leaves(es[area]));
  const actual = new Map(leaves(en));
  for (const key of new Set([...expected.keys(), ...actual.keys()])) {
    const a = expected.get(key), b = actual.get(key);
    const vars = (value) => [...(value ?? '').matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');
    if (a === undefined || b === undefined || vars(a) !== vars(b)) { parityErrors.push(`${area}.${key}`); continue; }
    const full = `${area}.${key}`;
    if (a === b && SPANISH_LIKE.test(a) && !UNTRANSLATED_ALLOW.has(full)
        && !full.startsWith('markets.live.instruments.')) untranslatedErrors.push(full);
  }
}
// Area EN sin area ES: clave huerfana de traduccion, tambien paridad rota.
for (const file of readdirSync(join(ROOT, 'lib/i18n/messages/en')).filter((f) => f.endsWith('.json'))) {
  const area = file.slice(0, -5);
  if (!(area in es)) parityErrors.push(`${area} (area EN sin area ES)`);
}
if (parityErrors.length) {
  console.error('i18n: ES/EN key or placeholder mismatch:', parityErrors.join(', '));
  process.exit(1);
}
if (untranslatedErrors.length) {
  console.error('i18n: EN identico al ES y con pinta de sin traducir:', untranslatedErrors.join(', '));
  process.exit(1);
}
// El compacto EN es generado, nunca a mano (leccion #7966): si no coincide
// byte a byte con el generador, la UI inglesa sirve claves desalineadas.
const compactError = compactEnglishError(join(ROOT, 'lib/i18n/messages'));
if (compactError) {
  console.error(compactError);
  process.exit(1);
}

const walk = (dir, out = []) => {
  for (const entry of readdirSync(dir)) {
    if (entry === "node_modules" || entry.startsWith(".")) continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if ([".ts", ".tsx"].includes(extname(full))) out.push(full);
  }
  return out;
};

// Cada fichero se lee UNA vez: las pasadas 1-4 releian el arbol entero
// (4 lecturas x 1.291 ficheros) en cada ejecucion del gate.
const sourceCache = new Map();
const readSource = (file) => {
  if (!sourceCache.has(file)) sourceCache.set(file, readFileSync(file, "utf8"));
  return sourceCache.get(file);
};

const files = [
  ...walk(join(ROOT, "app")),
  ...walk(join(ROOT, "components")),
  ...walk(join(ROOT, "lib")),
];

// Forma de clave del diccionario: segmentos camelCase, con dígitos o con
// guion bajo (`research.whatToBelieve.exit_multiple`), separados por puntos.
// Antes el guion bajo no entraba en la forma: una clave así ni se comprobaba
// en t() ni contaba como usada cuando llegaba por un mapa tipado (falsa
// huérfana), y quien la usaba tenía que renombrarla a camelCase.
const KEY_SHAPE = "[a-z][A-Za-z0-9_]*(?:\\.[A-Za-z0-9_]+)+";
// `t('a.b')` o `t("a.b")`: la clave va en el grupo 2.
const T_CALL_KEY = new RegExp(`\\bt\\(\\s*(['"])(${KEY_SHAPE})\\1`, "g");
// Cualquier literal con forma de clave (mapas tipado → t(variable)).
const KEY_LITERAL = new RegExp(`(['"])(${KEY_SHAPE})\\1`, "g");

const missingKeys = [];
for (const file of files) {
  const source = readSource(file);
  for (const match of source.matchAll(T_CALL_KEY)) {
    if (!validKeys.has(match[2])) {
      missingKeys.push(`${file.slice(ROOT.length + 1)}: ${match[2]}`);
    }
  }
}

/* ------------------------------------------------------------------ *
 * 2. Texto visible en ingles
 * ------------------------------------------------------------------ */

// Frases: coincidencia por contenida en un chunk de texto visible.
const ENGLISH_PHRASES = [
  "Loading...", "Loading…", "No results", "Search for a command", "Command Palette",
  "Show commands", "Something went wrong", "Try again", "Get started", "Learn more",
  "Read more", "Coming soon", "Under construction", "Not available", "No data",
  "Ticker Symbol", "Company Name", "Last Close", "Open Price",
  "Avg. Volume", "As of", "Updated at", "Created at", "Saved screen", "No match",
  "new match", "Portfolio totals exclude", "Work product",
  // Nulos: los canonicos son NA='N/D' y NO_CORRIDO='No corrido'.
  "N/A",
];

// Etiquetas enteras: coincidencia solo si el chunk ES la etiqueta.
const ENGLISH_LABELS = new Set([
  "Close", "Retry", "Undo", "Submit", "Cancel", "Delete", "Remove", "Dismiss",
  "Offline", "Not found", "Unknown", "Required", "Optional",
  "Example", "Missing", "PASS", "FAIL", "match", "Overview", "Settings",
  "Dashboard", "Welcome back", "Create account", "Sign in", "Sign out",
]);

// Se ignoran del todo los ficheros donde el ingles es correcto por diseno.
const ALLOW = [
  // Formato de datos parseados del backend, no copy de UI.
  "lib/glossary.ts",
  // Claves de objeto que viajan al data-engine, no etiquetas de interfaz.
  "lib/constants.ts",
  // server actions: sus "labels" son claves de registro del backend.
  "lib/actions/",
  // Los propios diccionarios y su infraestructura.
  "lib/i18n/t.ts",
  "lib/i18n/messages/",
  // Placeholders por locale («N/D» es, «N/A» en; «No corrido» / «Not run»):
  // son formato de datos, no copy de interfaz (format.ts).
  "lib/format.ts",
  // Kit Liquid Glass vendido tal cual (COPY VERBATIM, MIT,
  // bilalgursen/liquid-glass): no es copy de la app. Sus literales en ingles
  // ("Close", "No results") son los valores por defecto del kit y se
  // localizan en el punto de uso con sus props `labels`/`empty`; el unico
  // consumidor hoy (components/landing/PublicLanding.tsx) usa
  // GlassButton/GlassCard/GlassBadge, que no llevan esos literales.
  "components/liquid-glass/",
];

/** Texto visible de un fichero: literales de cadena y text nodes de JSX. */
const visibleChunks = (source) => {
  const chunks = [];
  const withoutComments = source
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/\/\/[^\n]*/g, (m) => m.replace(/[^\n]/g, " "));

  // Literales de cadena que NO son valores de atributo (`foo="bar"`).
  const literal = /(^|[=({\[,;:?&|!+\-*/%<>]\s*)('([^'\\\n]{2,})'|"([^"\\\n]{2,})"|`([^`\\]{2,})`)/g;
  for (const match of withoutComments.matchAll(literal)) {
    const value = match[3] ?? match[4] ?? match[5] ?? "";
    if (!/[\p{L}]/u.test(value)) continue;
    if (/^[a-z0-9_.-]+$/i.test(value) && !/[A-Z]/.test(value)) continue; // clave o enum
    chunks.push({ value, index: match.index });
  }

  // Text nodes de JSX: >texto<
  for (const match of withoutComments.matchAll(/>([^<>{}]*[a-zA-ZáéíóúñÁÉÍÓÚÑ][^<>{}]*)</g)) {
    const value = match[1].trim();
    if (value) chunks.push({ value, index: match.index });
  }

  return chunks;
};

const englishHits = [];
for (const file of files) {
  const rel = file.slice(ROOT.length + 1).replace(/\\/g, "/");
  if (ALLOW.some((prefix) => rel === prefix || rel.startsWith(prefix))) continue;
  // Generado: sin copy de interfaz (openapi.generated.ts son 40k lineas de
  // tipos). Ojo: SI se escanea para claves usadas (pasada 3), porque
  // glossary-keys.generated.ts y live-quote-instrument-keys.generated.ts
  // son el mapa que marca 301 claves como usadas; saltarlos ahi las
  // convierte en huerfanas falsas.
  if (rel.endsWith(".generated.ts")) continue;
  const source = readSource(file);
  for (const { value: chunk, index } of visibleChunks(source)) {
    const trimmed = chunk.trim();
    // Linea desde el indice del match: antes era slice+indexOf+split por
    // trozo (cuadratico en ficheros grandes y con la primera aparicion,
    // no la del trozo concreto).
    let line = 1;
    for (let i = 0; i < index; i += 1) if (source.charCodeAt(i) === 10) line += 1;
    if (ENGLISH_LABELS.has(trimmed)) {
      englishHits.push(`${rel}:~${line}  etiqueta  "${trimmed}"`);
      continue;
    }
    const phrase = ENGLISH_PHRASES.find((p) => trimmed.includes(p));
    if (phrase) englishHits.push(`${rel}:~${line}  "${phrase}"  ->  ${trimmed.slice(0, 80)}`);
  }
}

/* ------------------------------------------------------------------ *
 * 3. Claves huerfanas: en el diccionario pero sin uso
 * ------------------------------------------------------------------ */

/**
 * Claves que llegan a `t()` a traves de una variable: `t(item.labelKey)` en
 * components/knowledge-graph/KnowledgeGraphCanvas.tsx, con el labelKey
 * construido como literal en lib/knowledge-graph/graph-model.ts. Sin contar
 * esos literales como uso, todo el bloque `knowledgeGraph.detail.fields.*`
 * pareceria huerfano siendo copy que si se pinta.
 */
const used = new Set();
const literals = new Set();
for (const file of files) {
  const source = readSource(file);
  for (const match of source.matchAll(/\bt\(\s*(['"])([^'"\n]+)\1/g)) used.add(match[2]);
  // Solo literales con FORMA de clave (mismo patron que el chequeo 1): un
  // "cualquier cosa entre comillas" se come bloques enteros cuando hay
  // comillas sin parear en comentarios y esconde usos reales.
  for (const match of source.matchAll(KEY_LITERAL)) literals.add(match[2]);
}
for (const key of literals) if (validKeys.has(key)) used.add(key);

// Claves construidas por plantilla: t(`markets.hoy.tono.${pulso.tono}`) o
// t(`markets.resumenes.slots.${slot}.nombre`). Sin esto, cada clave que se
// pinta por plantilla salia como huerfana falsa y el ratchet dejaba de
// distinguir copy muerta de copy viva (auditoria 2026-12-15, G1). La
// interpolacion casa UN segmento de clave (sin puntos): un patron ancho
// esconderia huerfanas reales de areas enteras.
const templatePatterns = [];
// Solo plantillas que llegan de verdad a t(): se escanea la fuente SIN
// comentarios y solo se acepta la plantilla cuando es el argumento de una
// llamada t(`...`). Antes se aceptaba cualquier backtick con forma de clave
// en el texto bruto: un comentario con `t(`demo.a.${x}`)` (o una plantilla
// que nunca se pasa a t()) marcaba la clave como usada y el ratchet dejaba
// pasar huerfanas reales (fixture sintético del auditor, 2026-12-15).
const sourceNoComments = (src) => src
  .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
  .replace(/(^|[^:])\/\/[^\n]*/g, (m) => m.replace(/[^\n]/g, " "));
const T_TEMPLATE_CALL = /\bt\(\s*`([^`]+)`/g;
for (const file of files) {
  const source = sourceNoComments(readSource(file));
  for (const match of source.matchAll(T_TEMPLATE_CALL)) {
    const parts = match[1].split(/\$\{[^}]*\}/);
    if (parts.length < 2 || !parts[0].includes('.')) continue;
    const pattern = new RegExp(
      `^${parts.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[^.]+')}$`,
    );
    templatePatterns.push(pattern);
  }
}
for (const key of validKeys) {
  if (!used.has(key) && templatePatterns.some((p) => p.test(key))) used.add(key);
}

const orphans = [...validKeys].filter((k) => !used.has(k));

/**
 * Huerfanas conocidas, con motivo. RATCHET y no carta blanca: una huerfana
 * NUEVA es fallo, para que el diccionario no crezca solo con copy que nadie
 * pinta. Si una clave de esta lista empieza a usarse, el guard AVISA para
 * que se borre la entrada (aviso y no fallo porque 2 de las claves de
 * knowledgeGraph las va a consumir el trabajo de honestidad de fx6 y no
 * queremos bloquear ese landing).
 */
const KNOWN_ORPHANS = {
  // ExperienceModeForm consume options/hints por plantilla
  // (`settings.experience.options.${mode}`): el escaneo de literales no ve
  // las claves completas, pero se pintan en Ajustes.
  // TrackRecordCompanyList consume group_* por plantilla (`group_${value}`).
  // global-error se monta sin provider: consume errors.globalError.* leyendo
  // el diccionario del area directamente (no puede pasar por t()).
  'errors.globalError.title': 'consumida en app/global-error.tsx por acceso directo al diccionario (sin provider)',
  'errors.globalError.body': 'consumida en app/global-error.tsx por acceso directo al diccionario (sin provider)',
  'errors.globalError.reference': 'consumida en app/global-error.tsx por acceso directo al diccionario (sin provider)',
  'errors.globalError.retry': 'consumida en app/global-error.tsx por acceso directo al diccionario (sin provider)',
  'errors.globalError.htmlLang': 'consumida en app/global-error.tsx por acceso directo al diccionario (sin provider)',
  // Copy segura de errores del backend (bloque ERROR_MESSAGES trasladado de
  // lib/constants.ts): el mapeo codigo -> clave vive en lib/types/errors.ts,
  // fuera del carril que migro los diccionarios; se consume al adaptarlo.
  'errors.backend.invalidSymbol': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  'errors.backend.missingApiKey': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  'errors.backend.rateLimitExceeded': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  'errors.backend.databaseError': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  'errors.backend.externalApiError': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  'errors.backend.notFound': 'copy de error de backend; el mapeo codigo -> clave se adapta en lib/types/errors.ts',
  // Rechazos de la puerta de altas: el hook de better-auth no tiene provider
  // de i18n; lib/auth/signup-gate.ts consume el diccionario por acceso directo
  // (mismo patron que errors.globalError) y traduce por la cookie de idioma.
  'auth.signUp.gateBlocked': 'consumida en lib/auth/signup-gate.ts por acceso directo al diccionario (hook de auth sin provider)',
  'auth.signUp.gateRateLimited': 'consumida en lib/auth/signup-gate.ts por acceso directo al diccionario (hook de auth sin provider)',
  'auth.signUp.gateEmailNotAllowed': 'consumida en lib/auth/signup-gate.ts por acceso directo al diccionario (hook de auth sin provider)',
  // Vocabulario canonico del diseno (acciones, estados y etiquetas de tabla)
  // definido en el diccionario comun para que los componentes no reescriban
  // el copy uno a uno. Sin consumidor todavia: si acaba sin adoptarse, la
  // accion correcta es borrar la clave del diccionario del area
  // (lib/i18n/messages/es/<area>.json).
  'common.actions.regenerate': 'verbo canonico de accion del diseno, sin boton que lo consuma hoy',
  'common.actions.export': 'verbo canonico de accion del diseno, sin boton que lo consuma hoy',
  'common.states.empty': 'estado canonico de lista vacia, sin componente que lo consuma hoy',
  'common.states.error': 'estado canonico de error, sin componente que lo consuma hoy',
  'common.states.errorHint': 'estado canonico de error, sin componente que lo consuma hoy',
  'common.states.backendOfflineTitle': 'estado canonico de backend caido, sin componente que lo consuma hoy',
  'common.labels.company': 'etiqueta canonica de tabla, sin tabla que la consuma hoy',
  'common.labels.sector': 'etiqueta canonica de tabla, sin tabla que la consuma hoy',
  'common.labels.score': 'etiqueta canonica de tabla, sin tabla que la consuma hoy',
  'common.labels.coverage': 'etiqueta canonica de tabla, sin tabla que la consuma hoy',
  'common.labels.missing': 'etiqueta canonica de tabla, sin tabla que la consuma hoy',
  'ui.dialog.close': 'copy del dialogo/modal; el cierre todavia se localiza inline',
  'ui.dialog.confirm': 'copy del dialogo/modal; la confirmacion todavia se localiza inline',
  'ui.dialog.cancel': 'copy del dialogo/modal; la cancelacion todavia se localiza inline',
  'ui.command.placeholder': 'copy de la paleta de comandos, sin componente que lo consuma hoy',
  'ui.search.placeholder': 'copy del buscador, sin componente que lo consuma hoy',
  'nav.search': 'rotulo canonico de busqueda en la navegacion, sin consumidor hoy (la paleta usa ui.command.*)',
  'common.notRun': 'placeholder canonico de flujo no corrido; hoy lo pinta lib/format.ts (NO_CORRIDO) por locale, sin pasar por t()',
  'movers.gainers': 'rotulo de la tabla de movers; la pagina usa caption literal, pendiente de migrar',
  'movers.losers': 'rotulo de la tabla de movers; la pagina usa caption literal, pendiente de migrar',

  // Copy ES/EN preservada del trabajo D1 (discovery, knowledge, research y
  // screeners), pausado antes de cablear sus consumidores. Reserva finita y
  // temporal: al aterrizar cada consumidor hay que borrar su entrada aqui.
  'knowledgeGraph.page.edgesCaption': 'copy del grafo de conocimiento preservada del trabajo D1 (en pausa); la tabla de relaciones aun no pinta caption ni columna de procedencia',
  'knowledgeGraph.page.colProvenance': 'copy del grafo de conocimiento preservada del trabajo D1 (en pausa); la tabla de relaciones aun no pinta caption ni columna de procedencia',
  'screener.serverErrorHint': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.screenersTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.listMetaDescription': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.resultsTableCaption': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.colMatch': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.colLatestData': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.paginationAria': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.previous': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.next': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.pageOf': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.onlyMatches': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.kicker': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.runError': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.invalidFormula': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.adhocTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.incompleteWarning': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.savedTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.criteria.one': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.criteria.other': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.alertsOn': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.alertsOff': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.lastRun': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.run': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.running': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.editOrDelete': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.name': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.description': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.criteriaJson': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.orderBy': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.direction': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.notifyNew': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.saveChanges': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.deleteConfirm': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.deleteFilter': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.filterName': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.filterNamePlaceholder': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.seek': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.seekPlaceholder': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.rankingMetric': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.orderDirection': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.saveFilter': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.form.saveMetric': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.noSavedYet': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.builderTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.filterSaved': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.customMetricTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.customMetricSaved': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.customActiveTitle': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.noDescription': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.noCustomYet': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
  'screener.missingDataItem': 'copy de screeners preservada del trabajo D1 (en pausa); sus consumidores aterrizan con ese trabajo',
};

// Sin lista de transicion: las 12 claves que reservo la migracion ya se
// usan (9) o quedan arriba con su motivo (3). Una huerfana nueva falla.
const newOrphans = orphans.filter((k) => !(k in KNOWN_ORPHANS));
const staleOrphans = Object.keys(KNOWN_ORPHANS).filter((k) => !orphans.includes(k));

/* ------------------------------------------------------------------ */

/* ------------------------------------------------------------------ *
 * 4. t() LEGACY (siempre español) fuera de lib/
 * ------------------------------------------------------------------ */

// `t` de lib/i18n/t está fijado al español: en una página o componente pinta
// español aunque el usuario elija English en Ajustes. En app/, components/ y
// hooks/ se usa getT() (server) o useT() (client). Los imports de solo tipos
// (`import type { TranslationKey }`) siguen permitidos.
const legacyImports = [];
for (const file of [...files, ...walk(join(ROOT, "hooks"))]) {
  const rel = file.slice(ROOT.length + 1);
  if (rel.startsWith("lib/")) continue;
  const source = readSource(file);
  for (const m of source.matchAll(/import\s+(type\s+)?\{([^}]*)\}\s*from\s*['"]@\/lib\/i18n\/t['"]/g)) {
    if (m[1]) continue;
    const values = m[2].split(",").map((s) => s.trim()).filter((s) => s && !s.startsWith("type "));
    // Excepción: `const esT = t;` como valor por defecto de un parámetro `ti`
    // (helpers que el llamador debe invocar con su t del idioma activo).
    const onlyFallback = values.length === 1 && values[0] === "t" &&
      /const esT(: \w+)? = t;/.test(source) && !/(?<![\w.])t\(/.test(source);
    if (values.length && !onlyFallback) legacyImports.push(`${rel}: ${values.join(", ")}`);
  }
}

const unique = [...new Set(englishHits)];

if (missingKeys.length > 0) {
  console.error(`\ni18n: ${missingKeys.length} clave(s) de t() que no existen en lib/i18n/messages/es/:`);
  for (const hit of missingKeys) console.error(`  - ${hit}`);
}

if (unique.length > 0) {
  console.error(`\ni18n: ${unique.length} literal(es) en ingles en app/ o components/:`);
  for (const hit of unique) console.error(`  - ${hit}`);
}

if (newOrphans.length > 0) {
  console.error(`\ni18n: ${newOrphans.length} clave(s) sin uso NUEVA(S) (no estan en KNOWN_ORPHANS):`);
  for (const key of newOrphans) console.error(`  - ${key}`);
  console.error('  Usa la clave en un t() o, si el copy sobra, borrala del diccionario del area en lib/i18n/messages/es/.');
}

if (staleOrphans.length > 0) {
  console.error(`\ni18n (aviso, no fallo): ${staleOrphans.length} entrada(s) de KNOWN_ORPHANS ya no son huerfanas, borralas:`);
  for (const key of staleOrphans) console.error(`  - ${key}`);
}

if (legacyImports.length > 0) {
  console.error(`\ni18n: ${legacyImports.length} import(s) del t() LEGACY (siempre español) en app/, components/ o hooks/; usa getT() o useT():`);
  for (const hit of legacyImports) console.error(`  - ${hit}`);
}


/**
 * 5. Ratchet de texto en español escrito a mano (fuera de los diccionarios).
 * Heurística: literales y texto JSX con acentos o palabras españolas comunes,
 * sin comentarios ni tests. Cada fichero tiene un techo en
 * scripts/i18n-hardcoded-baseline.json: superarlo falla (pasa el texto a
 * lib/i18n/messages/{es,en}). Al traducir, el techo se baja con
 * `node scripts/check-i18n.mjs --update-baseline` (nunca se sube a mano).
 */
const HC_BASELINE_PATH = "scripts/i18n-hardcoded-baseline.json";
// Excepciones justificadas (decision de main, 10-dic-2026), no deuda:
// - app/api/moat/ranking/route.ts (1): el detail del 502 va en español inline
//   porque el guard route-json-english-error-guard exige los errores JSON de
//   route.ts en español (el usuario los ve crudos en el navegador).
// - app/manifest.ts (4): la PWA es monolingüe ES a proposito (lang: 'es');
//   traducir name/description romperia la decision de producto.
const HC_SKIP = [
  // Landing /en y demo pública: copy en INGLÉS a propósito; la heurística
  // las marca por la palabra inglesa "no" (falso positivo, auditoría
  // 2026-12-15 G1). Su copy vive en los diccionarios landing/demoExample.
  "app/(public)/en/page.tsx",
  "app/(public)/demo/page.tsx",
  // lib/help/journeys.ts: keywords son sinonimos de busqueda es/en, no copy
  // pintado; traducirlos a diccionario romperia el buscador bilingue.
  "lib/help/journeys.ts",
  // lib/support/feedback.ts: el cuerpo del correo interno al buzon de
  // soporte va en ingles a proposito (lo lee el equipo, no el usuario);
  // la heuristica lo marca por la palabra inglesa "no" de "(no session)".
  "lib/support/feedback.ts",
  "lib/i18n/messages/",
  "lib/actions/",
  // Los route handlers y la infraestructura de auth también tienen techo.
  // El baseline conserva sus mensajes ya existentes (incluidos errores JSON
  // en español que exige route-json-english-error-guard); no se excluye un
  // directorio entero, donde también puede entrar copy visible nueva.
  // Patrones que RECONOCEN texto de error del backend/pantalla para
  // clasificar la última copia buena; no es copy que se pinte.
  "lib/cache/last-good.ts",
  // Cadenas del backend en castellano usadas como CLAVE de traducción a
  // inglés (mapa ES->EN), no copy escrito a mano para la UI.
  "lib/research/bottleneck-text.ts",
  // Mapa de etiquetas de métricas con su compañero inglés
  // (metric-labels-en.ts): es el diccionario de ese dominio.
  "lib/research/metric-labels.ts",
  // Texto generado bilingüe por locale (pares ES/EN en el propio módulo).
  "lib/research/model-coherence.ts",
  "lib/research/fair-value-gap.ts",
  "lib/portfolio/holding-signals.ts",
  "lib/market/live-quotes.ts",
  // Internos del formateador por locale (pares ES/EN) y error interno
  // de datos de ejemplo, nunca copy de interfaz.
  "lib/format.ts",
  "lib/demo/msft-example.ts",
  // «Error 404» es universal; el resto de la página usa t().
  "components/errors/NotFoundContent.tsx",
  // Kit Liquid Glass vendido tal cual (COPY VERBATIM, MIT): sus fuentes GLSL
  // (`#version 300 es`) y su codigo como cadena no son copy de interfaz;
  // ver tambien hcIsCode() abajo.
  "components/liquid-glass/",
];
const hcWalk = (dir, out = []) => {
  for (const entry of readdirSync(dir)) {
    if (entry === "node_modules" || entry.startsWith(".")) continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) hcWalk(full, out);
    else if ([".ts", ".tsx"].includes(extname(full)) && !/\.(test|spec)\.tsx?$/.test(full) && !full.endsWith(".generated.ts")) out.push(full);
  }
  return out;
};
const hcVisible = (src) => {
  const out = [];
  const s = src
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/(^|[^:])\/\/[^\n]*/g, (m) => m.replace(/[^\n]/g, " "))
    // Los argumentos de console.* son logs de diagnostico, no copy que se
    // pinte: `console.error('RankingStream error:', e)` no es texto de
    // interfaz en ningun idioma y no debe contar contra el techo.
    .replace(
      /\bconsole\.(?:log|error|warn|info|debug)\(\s*('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`)/g,
      (m, lit) => m.replace(lit, (x) => x.replace(/[^\n]/g, " ")),
    );
  const lit = /(^|[=({\[,;:?&|!+\-*/%<>]\s*)('([^'\\\n]{2,})'|"([^"\\\n]{2,})"|`([^`\\]{2,})`)/g;
  for (const m of s.matchAll(lit)) {
    const v = m[3] ?? m[4] ?? m[5] ?? "";
    if (/\p{L}/u.test(v)) out.push(v);
  }
  for (const m of s.matchAll(/>([^<>{}]*[a-zA-ZáéíóúñÁÉÍÓÚÑ][^<>{}]*)</g)) {
    const v = m[1].trim();
    if (v) out.push(v);
  }
  for (const m of s.matchAll(/\b(?:title|placeholder|aria-label|alt|label|description)=["']([^"']{3,})["']/g)) out.push(m[1]);
  return out;
};
const HC_WORDS =
  /(^|[\s(¿¡«])(de|la|el|que|los|las|para|con|sin|por|una|un|del|al|tu|tus|no|hay|más|es|está|son|aún|todavía|ver|cargar|guardar|cancelar|cerrar|buscar|eliminar|añadir|crear|editar|volver|precio|cartera|posiciones|datos|error|valor|fecha|ventas?|compras?|dividendos?|impuestos?|ganancias?|pérdidas?)(?=[\s.,:;!?)»…]|$)/i;
const hcIsSpanish = (v) => {
  if (/^[a-z0-9_.\-/:@#]+$/i.test(v)) return false;
  if (/[áéíóúñÁÉÍÓÚÑ¿¡]/.test(v)) return true;
  return HC_WORDS.test(v) && /\s/.test(v);
};
/**
 * Codigo como cadena, nunca copy de interfaz. Dos falsos positivos reales
 * (main 7c2cffea): las fuentes GLSL empiezan por `#version 300 es` y la `es`
 * del perfil GLSL ES dispara HC_WORDS; y un literal de plantilla con codigo
 * JS (`hl?.parentElement`) dispara la palabra `el`. El encadenamiento
 * opcional `?.` no aparece en copy de interfaz. Tampoco aparecen `&&`,
 * `=>` ni anotaciones de tipo (`error: string`): son el rastro de un trozo
 * de codigo que la heuristica de literales ha capturado entre dos backticks
 * o comillas que no formaban pareja (lib/diferenciadores/cartera.ts,
 * lib/research/community-thesis-input.ts en main 7585c067).
 */
const hcIsCode = (v) => {
  if (v.trimStart().startsWith("#version ")) return true;
  if (v.includes("?.")) return true;
  if (v.includes("&&") || v.includes("=>")) return true;
  if (/:\s*(?:string|number|boolean)\b/.test(v)) return true;
  return false;
};
const hcCounts = {};
for (const dir of ["app", "components", "lib", "hooks"]) {
  for (const file of hcWalk(dir)) {
    const rel = file.split("\\").join("/");
    if (HC_SKIP.some((p) => rel.startsWith(p))) continue;
    const n = hcVisible(readFileSync(file, "utf8")).filter((v) => hcIsSpanish(v) && !hcIsCode(v)).length;
    if (n > 0) hcCounts[rel] = n;
  }
}
const hcSorted = Object.fromEntries(Object.entries(hcCounts).sort(([a], [b]) => a.localeCompare(b)));
if (process.argv.includes("--update-baseline")) {
  writeFileSync(HC_BASELINE_PATH, `${JSON.stringify(hcSorted, null, 2)}\n`);
  console.log(`i18n: techo de texto en español escrito a mano actualizado (${Object.keys(hcSorted).length} ficheros).`);
}
const hcBaseline = JSON.parse(readFileSync(HC_BASELINE_PATH, "utf8"));
const hardcodedOver = Object.entries(hcCounts)
  .filter(([rel, n]) => n > (hcBaseline[rel] ?? 0))
  .map(([rel, n]) => `${rel}: ${n} trozos en español escritos a mano (techo ${hcBaseline[rel] ?? 0})`);
const hardcodedBelow = Object.entries(hcBaseline).filter(([rel, n]) => (hcCounts[rel] ?? 0) < n).length;
if (hardcodedOver.length > 0) {
  console.error(`\ni18n: ${hardcodedOver.length} fichero(s) con MAS texto en español escrito a mano que su techo (${HC_BASELINE_PATH}):`);
  for (const hit of hardcodedOver) console.error(`  - ${hit}`);
  console.error("  Pasa el texto a lib/i18n/messages/{es,en} y usa t()/useT()/getT().");
}
if (hardcodedBelow > 0) {
  console.error(`\ni18n (aviso, no fallo): ${hardcodedBelow} fichero(s) ya tienen menos texto en español que su techo; bájalo con --update-baseline.`);
}

if (missingKeys.length > 0 || unique.length > 0 || newOrphans.length > 0 || legacyImports.length > 0 || hardcodedOver.length > 0) {
  console.error(
    "\nVer lib/i18n/README.md. Los anglicismos aceptados (Watchlist, Screeners, Sharpe, CAGR, PER (TTM)...) no deben aparecer aqui.\n",
  );
  process.exit(1);
}

console.log(
  `i18n ok: ${validKeys.size} claves, ${files.length} ficheros, 0 literales en ingles, ${orphans.length} huerfana(s) conocida(s) y listada(s).`,
);
