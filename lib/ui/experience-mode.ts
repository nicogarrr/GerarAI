/**
 * Nivel de detalle de la interfaz: «Simple», «Intermedio» o «Experto».
 *
 * Valores guardados (cuenta y cookie): `principiante` (= Simple),
 * `intermedio` y `avanzado` (= Experto). Se conservan los valores
 * históricos para no perder la elección de quien ya la tenía guardada;
 * al leer se aceptan también los alias visibles `simple` y `experto`.
 *
 * Persistencia: la elección se guarda en la cuenta (campo
 * `experienceMode` del documento de usuario, como el horizonte) y se
 * refleja en la cookie `gerarai_experience_mode` de este navegador. Al
 * pintar manda la cuenta; la cookie es el respaldo de este navegador.
 * Sin elección en ninguno de los dos sitios el modo efectivo es
 * «principiante» (Simple): es el nivel que se ve marcado en Perfil y
 * el que pinta Inicio y la ficha, sin jerga de entrada. «Primeros
 * pasos» sigue ofreciendo elegir antes de seguir (hasExperienceModeChoice
 * distingue «sin elección» del nivel efectivo).
 *
 * Qué cambia el nivel — y qué no:
 * - Simple (principiante): resumen en lenguaje llano y siguiente paso
 *   visibles sin tocar nada; el detalle técnico queda plegado tras un
 *   toque grande.
 * - Intermedio: densidad media, resumen breve sin explicaciones
 *   básicas repetidas; el detalle técnico sigue a un toque, en la
 *   misma pantalla.
 * - Experto (avanzado): el detalle técnico se ve de entrada y no se
 *   repiten las explicaciones básicas.
 * - Ningún módulo, dato ni cifra se oculta ni cambia en ningún nivel:
 *   las cifras son las mismas; solo cambia cuánto contexto las
 *   acompaña y si el detalle viene abierto o plegado.
 */
import type { TranslationKey } from '@/lib/i18n/messages';

export const EXPERIENCE_MODE_COOKIE = 'gerarai_experience_mode';

export type ExperienceMode = 'principiante' | 'intermedio' | 'avanzado';

export const EXPERIENCE_MODES: readonly ExperienceMode[] = ['principiante', 'intermedio', 'avanzado'];

export const DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'principiante';

export function isExperienceMode(value: unknown): value is ExperienceMode {
  return value === 'principiante' || value === 'intermedio' || value === 'avanzado';
}

/** Densidad progresiva: 0 Simple, 1 Intermedio, 2 Experto. */
export function experienceRank(mode: ExperienceMode): 0 | 1 | 2 {
  return mode === 'principiante' ? 0 : mode === 'intermedio' ? 1 : 2;
}

/**
 * Elección guardada (cuenta o cookie) -> modo, o null si no hay elección
 * válida. Null es información: significa «todavía no ha elegido» y es lo
 * que hace que el onboarding ofrezca la elección en el primer uso.
 * Acepta los alias visibles: `simple` = principiante, `experto` = avanzado.
 */
export function parseExperienceModeChoice(value: unknown): ExperienceMode | null {
  if (value === 'simple') return 'principiante';
  if (value === 'experto') return 'avanzado';
  return isExperienceMode(value) ? value : null;
}

/** Valor guardado (o cualquier entrada) -> modo válido, fail-safe. */
export function parseExperienceMode(value: string | null | undefined): ExperienceMode {
  return parseExperienceModeChoice(value) ?? DEFAULT_EXPERIENCE_MODE;
}

/**
 * Modo efectivo al pintar: manda la elección de la cuenta (sigue al
 * usuario entre dispositivos); si la cuenta no tiene elección, la de la
 * cookie de este navegador; si ninguna, Simple (el defecto marcado).
 */
export function resolveExperienceMode(
  account: unknown,
  cookie: string | null | undefined,
): ExperienceMode {
  return parseExperienceModeChoice(account)
    ?? parseExperienceModeChoice(cookie)
    ?? DEFAULT_EXPERIENCE_MODE;
}

/** ¿Ya eligió nivel en la cuenta o en este navegador? */
export function hasExperienceModeChoice(
  account: unknown,
  cookie: string | null | undefined,
): boolean {
  return parseExperienceModeChoice(account) !== null
    || parseExperienceModeChoice(cookie) !== null;
}

/**
 * Jerga visible en la navegación (auditoría principiante 2026-12-15:
 * «jerga desde el primer minuto»): en Simple, los destinos cuyo nombre
 * es una sigla o un anglicismo (Watchlist, Insider, 13F, DCA, ProPicks,
 * What-If…) o un nombre que no dice qué hay dentro (Inteligencia,
 * Laboratorio, Cuellos de botella…) se llaman por lo que hacen, en
 * lenguaje llano. Toda descripción de destino del catálogo tiene su
 * versión llana: en Simple ninguna tarjeta de hub ni resultado del
 * buscador explica un destino con jerga (amplitud, mediana, futuros…).
 * Intermedio y Experto conservan el nombre técnico de siempre: mismo
 * destino, misma ruta, solo cambia la etiqueta. Las claves llanas viven en
 * `nav.itemsPlain.*` / `nav.descriptionsPlain.*` (es y en).
 */
const PLAIN_LABEL_KEYS: Readonly<Partial<Record<TranslationKey, TranslationKey>>> = {
  'nav.screeners': 'nav.itemsPlain.screeners',
  'nav.items.watchlist': 'nav.itemsPlain.watchlist',
  'nav.items.insider': 'nav.itemsPlain.insider',
  'nav.items.ownership': 'nav.itemsPlain.ownership',
  'nav.items.oportunidadesDca': 'nav.itemsPlain.oportunidadesDca',
  'nav.items.propicks': 'nav.itemsPlain.propicks',
  'nav.items.whatIf': 'nav.itemsPlain.whatIf',
  'nav.items.exposiciones': 'nav.itemsPlain.exposiciones',
  'nav.items.accionesCorp': 'nav.itemsPlain.accionesCorp',
  'nav.items.estresHistorico': 'nav.itemsPlain.estresHistorico',
  'nav.items.calendarioMacro': 'nav.itemsPlain.calendarioMacro',
  'nav.items.temas': 'nav.itemsPlain.temas',
  'nav.items.cripto': 'nav.itemsPlain.cripto',
  'nav.items.inteligencia': 'nav.itemsPlain.inteligencia',
  'nav.items.laboratorio': 'nav.itemsPlain.laboratorio',
  'nav.items.cuellos': 'nav.itemsPlain.cuellos',
  'nav.items.resumenes': 'nav.itemsPlain.resumenes',
  'nav.items.export': 'nav.itemsPlain.export',
};

const PLAIN_DESCRIPTION_KEYS: Readonly<Partial<Record<TranslationKey, TranslationKey>>> = {
  'nav.descriptions.screener': 'nav.descriptionsPlain.screener',
  'nav.descriptions.watchlist': 'nav.descriptionsPlain.watchlist',
  'nav.descriptions.insider': 'nav.descriptionsPlain.insider',
  'nav.descriptions.ownership': 'nav.descriptionsPlain.ownership',
  'nav.descriptions.inversores': 'nav.descriptionsPlain.inversores',
  'nav.descriptions.propicks': 'nav.descriptionsPlain.propicks',
  'nav.descriptions.temas': 'nav.descriptionsPlain.temas',
  'nav.descriptions.calendarioMacro': 'nav.descriptionsPlain.calendarioMacro',
  'nav.descriptions.recomendaciones': 'nav.descriptionsPlain.recomendaciones',
  'nav.descriptions.comunidad': 'nav.descriptionsPlain.comunidad',
  'nav.descriptions.hoy': 'nav.descriptionsPlain.hoy',
  'nav.descriptions.resumenes': 'nav.descriptionsPlain.resumenes',
  'nav.descriptions.panoramaMercado': 'nav.descriptionsPlain.panoramaMercado',
  'nav.descriptions.cuellos': 'nav.descriptionsPlain.cuellos',
  'nav.descriptions.cripto': 'nav.descriptionsPlain.cripto',
  'nav.descriptions.comparador': 'nav.descriptionsPlain.comparador',
};

/** Etiqueta de navegación según nivel: llana en Simple, técnica en el resto. */
export function plainLabelKey(labelKey: TranslationKey, mode: ExperienceMode): TranslationKey {
  return mode === 'principiante' ? (PLAIN_LABEL_KEYS[labelKey] ?? labelKey) : labelKey;
}

/** Descripción de destino según nivel: llana en Simple, técnica en el resto. */
export function plainDescriptionKey(descriptionKey: TranslationKey, mode: ExperienceMode): TranslationKey {
  return mode === 'principiante' ? (PLAIN_DESCRIPTION_KEYS[descriptionKey] ?? descriptionKey) : descriptionKey;
}
