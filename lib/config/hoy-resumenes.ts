/**
 * Pantalla «Hoy» (pulso del mercado) y resúmenes de sesión: encendidas
 * por defecto (orden de Nicolás, 2026-12-14: encender todo lo seguro).
 * Solo leen cotizaciones ya traídas por Mercados; la redacción IA de los
 * resúmenes se genera solo a petición. Interruptor de apagado de
 * emergencia por pantalla: `PULSO_HOY_ENABLED=0` (o `false`/`off`) y
 * `RESUMENES_SESION_ENABLED=0` (o `false`/`off`).
 *
 * No son `NEXT_PUBLIC_*`: la decisión se lee en el servidor (page y
 * acciones), como `DIFERENCIADORES_P13_ENABLED`. Un cliente no debe
 * decidir si la pantalla existe.
 */
function encendidoPorDefecto(valor: string | undefined): boolean {
    const normalizado = (valor ?? '').trim().toLowerCase();
    return normalizado !== '0' && normalizado !== 'false' && normalizado !== 'off';
}

export function isHoyPulsoEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return encendidoPorDefecto(env.PULSO_HOY_ENABLED);
}

export function isResumenesSesionEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return encendidoPorDefecto(env.RESUMENES_SESION_ENABLED);
}
