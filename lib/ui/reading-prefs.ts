import {
  parseExperienceModeChoice,
  type ExperienceMode,
} from './experience-mode';
import { parseTextSizeChoice, type TextSize } from './text-size';

/**
 * Herencia de las preferencias de lectura elegidas sin cuenta.
 *
 * En la portada y el ejemplo públicos se puede elegir nivel de detalle
 * (Simple/Intermedio/Experto) y tamaño de letra antes de registrarse:
 * la elección vive en las cookies de este navegador y ya manda al
 * pintar las páginas públicas y, tras entrar, las de la app mientras la
 * cuenta no tenga elección propia (resolveExperienceMode /
 * resolveTextSize: cuenta > cookie > defecto).
 *
 * Para que la elección siga a la persona entre dispositivos, al entrar
 * con una cuenta sin elección propia se persiste en la cuenta el valor
 * de la cookie. Si la cuenta ya eligió, su elección manda y la cookie
 * no se hereda ni se pisa.
 */
export interface InheritedReadingPrefs {
  mode: ExperienceMode | null;
  textSize: TextSize | null;
}

export function inheritedReadingPrefs(
  accountMode: unknown,
  cookieMode: unknown,
  accountTextSize: unknown,
  cookieTextSize: unknown,
): InheritedReadingPrefs {
  return {
    mode: parseExperienceModeChoice(accountMode) === null
      ? parseExperienceModeChoice(cookieMode)
      : null,
    textSize: parseTextSizeChoice(accountTextSize) === null
      ? parseTextSizeChoice(cookieTextSize)
      : null,
  };
}
