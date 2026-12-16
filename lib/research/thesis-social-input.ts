import type { TranslationKey } from '@/lib/i18n/t';
import { createTranslator, type TranslationVars } from '@/lib/i18n/translate';
import { requestLocale } from '@/lib/research/backend-error-locale';
import { AppError } from '@/lib/types/errors';
import { looksLikeTicker } from './ticker-shape';

/** Keep the validation code typed until the server action knows the request locale. */
export class ThesisInputError extends AppError {
  private readonly key: TranslationKey;
  private readonly vars?: TranslationVars;

  constructor(key: TranslationKey, vars?: TranslationVars) {
    super(createTranslator('es')(key, vars), 'INPUT', 422);
    this.key = key;
    this.vars = vars;
  }

  async localized(): Promise<string> {
    return createTranslator(await requestLocale())(this.key, this.vars);
  }
}

// Las anotaciones de una server action no restringen la entrada en ejecución.
// La política de titulares, permisos, moderación y cuotas sigue en el motor.
export function positiveId(value: number): number {
  if (!Number.isSafeInteger(value) || value < 1 || value > 2_147_483_647) {
    throw new ThesisInputError('errors.thesisInput.id');
  }
  return value;
}

export function checkedTicker(raw: string): string {
  const symbol = typeof raw === 'string' ? raw.trim() : '';
  // Recibimos un símbolo, no un segmento URL ya codificado. No aceptar
  // equivalentes Unicode que cambien de identidad al pasar a mayúsculas.
  if (!/^[a-zA-Z0-9.^=-]+$/.test(symbol) || !looksLikeTicker(symbol)) {
    throw new ThesisInputError('errors.thesisInput.symbol');
  }
  return symbol.toUpperCase();
}

export function thesisPath(ticker: string, suffix: string): string {
  return `/api/thesis/${encodeURIComponent(checkedTicker(ticker))}${suffix}`;
}

export function checkedChoice<T extends string>(value: T, allowed: readonly T[]): T {
  if (!allowed.includes(value)) {
    throw new ThesisInputError('errors.thesisInput.choice');
  }
  return value;
}

// Mismos espacios y límites en puntos de código que _clean_text en el motor.
export function checkedText(value: string, max: number, optional = false): string {
  if (typeof value !== 'string') throw new ThesisInputError('errors.thesisInput.expectedText');
  const text = value.trim().replace(/\s+/gu, ' ');
  if (!optional && !text) throw new ThesisInputError('errors.thesisInput.emptyText');
  if (text.length > max * 2 || [...text].length > max) {
    throw new ThesisInputError('errors.thesisInput.maxText', { max: String(max) });
  }
  return text;
}
