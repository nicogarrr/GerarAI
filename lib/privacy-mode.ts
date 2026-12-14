/**
 * Modo privacidad (P6): oculta los importes marcados con
 * `data-private-amount` (valor de cartera, coste, ganancia, objetivos)
 * para compartir pantalla sin enseñar cifras. Es solo presentación en
 * este navegador: no cambia datos ni permisos, y los porcentajes y
 * precios de mercado siguen visibles a propósito.
 */
export const PRIVACY_MODE_KEY = 'gerarai-privacy-mode';

export function isPrivacyModeOn(): boolean {
  try {
    return window.localStorage.getItem(PRIVACY_MODE_KEY) === 'on';
  } catch {
    return false;
  }
}

export function applyPrivacyMode(on: boolean): void {
  document.documentElement.dataset.privacyMode = on ? 'on' : 'off';
  try {
    window.localStorage.setItem(PRIVACY_MODE_KEY, on ? 'on' : 'off');
  } catch {
    // Sin almacenamiento (modo privado del navegador): vale para la sesión.
  }
}

/** Aplica el estado guardado al montar el shell autenticado. */
export function initPrivacyMode(): boolean {
  const on = isPrivacyModeOn();
  document.documentElement.dataset.privacyMode = on ? 'on' : 'off';
  return on;
}
