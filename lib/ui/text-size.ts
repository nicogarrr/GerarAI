/**
 * Tamaño de letra de la interfaz: pequeña, normal, grande o muy grande.
 *
 * Persistencia: la elección se guarda en la cuenta (campo `textSize`
 * del documento de usuario) y se refleja en la cookie
 * `gerarai_text_size` de este navegador. Al pintar manda la cuenta;
 * la cookie es el respaldo local y permite aplicar el tamaño también
 * en páginas públicas antes de iniciar sesión.
 *
 * La escala se aplica en `app/globals.css` como porcentaje sobre el
 * tamaño raíz (`html[data-text-size=...] { font-size: ...% }`), nunca
 * en píxeles fijos: así se suma al zoom y al tamaño de fuente que la
 * persona ya tenga en su navegador o sistema, en vez de pisarlo.
 * Todo lo que usa rem (texto, espaciados y objetivos táctiles de
 * Tailwind) escala de verdad; el zoom del navegador sigue intacto.
 */
export const TEXT_SIZE_COOKIE = 'gerarai_text_size';

export type TextSize = 'pequena' | 'normal' | 'grande' | 'muy-grande';

export const TEXT_SIZES: readonly TextSize[] = ['pequena', 'normal', 'grande', 'muy-grande'];

export const DEFAULT_TEXT_SIZE: TextSize = 'normal';

/** Porcentaje sobre la raíz que aplica globals.css por tamaño. */
export const TEXT_SIZE_SCALE: Record<TextSize, number> = {
  pequena: 94,
  normal: 100,
  grande: 113,
  'muy-grande': 125,
};

export function isTextSize(value: unknown): value is TextSize {
  return value === 'pequena' || value === 'normal' || value === 'grande' || value === 'muy-grande';
}

/** Elección guardada (cuenta o cookie) -> tamaño, o null si no hay. */
export function parseTextSizeChoice(value: unknown): TextSize | null {
  return isTextSize(value) ? value : null;
}

/**
 * Tamaño efectivo al pintar: manda la cuenta (sigue al usuario entre
 * dispositivos); si no tiene elección, la cookie de este navegador;
 * si ninguna, normal.
 */
export function resolveTextSize(account: unknown, cookie: unknown): TextSize {
  return parseTextSizeChoice(account) ?? parseTextSizeChoice(cookie) ?? DEFAULT_TEXT_SIZE;
}
