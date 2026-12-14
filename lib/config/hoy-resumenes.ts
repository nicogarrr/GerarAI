/**
 * Pantalla «Hoy» (pulso del mercado) y resúmenes de sesión: creadas pero
 * apagadas hasta que el dueño las active. Sin el flag exacto en `1` las
 * rutas responden 404 y no aparecen en la navegación; el código queda
 * listo para encenderlas sin otro despliegue de funcionalidad.
 *
 * No son `NEXT_PUBLIC_*`: la decisión se lee en el servidor (page y
 * acciones), como `PRICING_PAGE_ENABLED` (ver `lib/config/pricing.ts`).
 * Un cliente no debe decidir si la pantalla existe.
 */
export function isHoyPulsoEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return (env.PULSO_HOY_ENABLED ?? '').trim() === '1';
}

export function isResumenesSesionEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return (env.RESUMENES_SESION_ENABLED ?? '').trim() === '1';
}
