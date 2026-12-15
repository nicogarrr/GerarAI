/**
 * Preferencias de accesibilidad elegidas por la persona (Ajustes), además de
 * las del sistema operativo. Hasta ahora solo mandaba el sistema
 * (prefers-contrast / prefers-reduced-motion en globals.css): quien no sabe
 * tocar los ajustes del móvil —persona de 50 años, poco móvil, 4/10 en la
 * prueba— no tenía forma de agrandar el texto, subir el contraste o parar
 * el movimiento desde la propia app.
 *
 * Se guardan en localStorage (es una preferencia del aparato, como el
 * idioma de lectura) y se aplican como data-* en <html> antes de pintar
 * (script temprano en app/layout.tsx) para que no haya un primer fotograma
 * con el tamaño/contraste contrario. globals.css traduce cada data-*.
 */
export type TextSizePreference = 'normal' | 'large' | 'xlarge';
export type ContrastPreference = 'auto' | 'more';
export type MotionPreference = 'auto' | 'reduced';
export type TouchPreference = 'normal' | 'comfortable';

export interface AccessibilityPreferences {
    textSize: TextSizePreference;
    contrast: ContrastPreference;
    motion: MotionPreference;
    touch: TouchPreference;
}

export const ACCESSIBILITY_STORAGE_KEY = 'gerarai-accessibility';

export const DEFAULT_ACCESSIBILITY_PREFERENCES: AccessibilityPreferences = {
    textSize: 'normal',
    contrast: 'auto',
    motion: 'auto',
    touch: 'normal',
};

const TEXT_SIZES: readonly TextSizePreference[] = ['normal', 'large', 'xlarge'];

/** Lee un valor guardado sin confiar en él: cualquier cosa rara = defecto. */
export function parseAccessibilityPreferences(raw: string | null | undefined): AccessibilityPreferences {
    if (!raw) return { ...DEFAULT_ACCESSIBILITY_PREFERENCES };
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch {
        return { ...DEFAULT_ACCESSIBILITY_PREFERENCES };
    }
    if (typeof parsed !== 'object' || parsed === null) {
        return { ...DEFAULT_ACCESSIBILITY_PREFERENCES };
    }
    const record = parsed as Record<string, unknown>;
    return {
        textSize: TEXT_SIZES.includes(record.textSize as TextSizePreference)
            ? (record.textSize as TextSizePreference)
            : 'normal',
        contrast: record.contrast === 'more' ? 'more' : 'auto',
        motion: record.motion === 'reduced' ? 'reduced' : 'auto',
        touch: record.touch === 'comfortable' ? 'comfortable' : 'normal',
    };
}

export function serializeAccessibilityPreferences(prefs: AccessibilityPreferences): string {
    return JSON.stringify(prefs);
}

/** Aplica las preferencias como data-* en <html> (lo que lee globals.css). */
export function applyAccessibilityPreferences(
    prefs: AccessibilityPreferences,
    root: { dataset: Record<string, string | undefined> },
): void {
    root.dataset.textSize = prefs.textSize;
    root.dataset.contrast = prefs.contrast;
    root.dataset.motion = prefs.motion;
    root.dataset.touch = prefs.touch;
}

export function readAccessibilityPreferences(): AccessibilityPreferences {
    try {
        return parseAccessibilityPreferences(window.localStorage.getItem(ACCESSIBILITY_STORAGE_KEY));
    } catch {
        return { ...DEFAULT_ACCESSIBILITY_PREFERENCES };
    }
}

export function saveAccessibilityPreferences(prefs: AccessibilityPreferences): void {
    try {
        window.localStorage.setItem(ACCESSIBILITY_STORAGE_KEY, serializeAccessibilityPreferences(prefs));
    } catch {
        // Sin almacenamiento (modo privado) la elección vale para esta visita.
    }
    applyAccessibilityPreferences(prefs, document.documentElement);
}

/**
 * Script temprano (antes de pintar) con la misma lógica de lectura: si el
 * texto grande solo se aplicara al hidratar, la página saltaría de tamaño
 * delante de quien más necesita que no salte. Constante sin datos de
 * usuario; el nonce CSP lo autoriza en app/layout.tsx.
 */
export const ACCESSIBILITY_EARLY_SCRIPT = `(function(){try{var p=JSON.parse(window.localStorage.getItem('${ACCESSIBILITY_STORAGE_KEY}')||'{}');var d=document.documentElement.dataset;d.textSize=['large','xlarge'].indexOf(p.textSize)>=0?p.textSize:'normal';d.contrast=p.contrast==='more'?'more':'auto';d.motion=p.motion==='reduced'?'reduced':'auto';d.touch=p.touch==='comfortable'?'comfortable':'normal';}catch(e){}})();`;
