/**
 * Primera entrada («Empieza aquí»).
 *
 * Quien entra por primera vez —cuenta recién aprobada y sin nivel de
 * detalle elegido ni en la cuenta ni en este navegador— no aterriza en
 * el panel completo: aterriza en una ruta corta (resumen en lenguaje
 * llano, riesgo y diversificación, elección de nivel sin preselección
 * y tres pasos). En cuanto elige nivel, Inicio vuelve a ser el panel.
 *
 * La salida de emergencia es explícita y no finge una elección:
 * `/inicio?panel=1` muestra el panel sin guardar ningún nivel, para
 * quien ya conoce la app y entra desde un navegador nuevo. La guía
 * volverá a ofrecerse en la siguiente entrada sin el parámetro hasta
 * que elija nivel en la guía o en Ajustes > Perfil.
 */
export const FIRST_RUN_PANEL_PARAM = 'panel';

export function shouldShowFirstRun(input: {
    /** ¿Ya eligió nivel de detalle en la cuenta o en este navegador? */
    experienceChosen: boolean;
    /** Valor del parámetro `panel` de la URL, si viene. */
    panelParam: string | string[] | undefined;
}): boolean {
    if (input.experienceChosen) return false;
    const panel = Array.isArray(input.panelParam) ? input.panelParam[0] : input.panelParam;
    return panel !== '1';
}

/** Ruta corta de la primera entrada: tres pasos, en orden. */
export const FIRST_RUN_ROUTE = [
    { key: 'follow', href: '/watchlist?anadir=1' },
    { key: 'read', href: '/research' },
    { key: 'alert', href: '/alerts' },
] as const;

export type FirstRunStepKey = (typeof FIRST_RUN_ROUTE)[number]['key'];
