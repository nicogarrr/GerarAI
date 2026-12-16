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
 *
 * Elegir nivel NO expulsa a la persona al panel completo: el selector
 * navega a `/inicio?guia=1`, que mantiene la guía (con el nivel ya
 * guardado) para que pueda seguir la ruta corta de tres pasos que
 * viene debajo. Antes, el refresh tras guardar hacía desaparecer la
 * guía entera y los pasos quedaban inalcanzables justo cuando tocaba
 * seguirlos: la rampa se cortaba en su primer peldaño. Sin el
 * parámetro, con nivel elegido Inicio sigue siendo el panel.
 */
export const FIRST_RUN_PANEL_PARAM = 'panel';
export const FIRST_RUN_GUIDE_PARAM = 'guia';

export function shouldShowFirstRun(input: {
    /** ¿Ya eligió nivel de detalle en la cuenta o en este navegador? */
    experienceChosen: boolean;
    /** Valor del parámetro `panel` de la URL, si viene. */
    panelParam: string | string[] | undefined;
    /** Valor del parámetro `guia`: seguir en la guía tras elegir nivel. */
    guideParam?: string | string[] | undefined;
}): boolean {
    const panel = Array.isArray(input.panelParam) ? input.panelParam[0] : input.panelParam;
    if (panel === '1') return false;
    const guide = Array.isArray(input.guideParam) ? input.guideParam[0] : input.guideParam;
    if (guide === '1') return true;
    return !input.experienceChosen;
}

/** Ruta corta de la primera entrada: tres pasos, en orden. */
export const FIRST_RUN_ROUTE = [
    {
        key: 'follow', href: '/watchlist?anadir=1',
        titleKey: 'home.firstRun.steps.follow.title',
        bodyKey: 'home.firstRun.steps.follow.body',
        ctaKey: 'home.firstRun.steps.follow.cta',
    },
    {
        key: 'read', href: '/research',
        titleKey: 'home.firstRun.steps.read.title',
        bodyKey: 'home.firstRun.steps.read.body',
        ctaKey: 'home.firstRun.steps.read.cta',
    },
    {
        key: 'alert', href: '/alerts',
        titleKey: 'home.firstRun.steps.alert.title',
        bodyKey: 'home.firstRun.steps.alert.body',
        ctaKey: 'home.firstRun.steps.alert.cta',
    },
] as const;

export type FirstRunStepKey = (typeof FIRST_RUN_ROUTE)[number]['key'];
