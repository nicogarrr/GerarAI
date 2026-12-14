/**
 * Objetivos FIRE y rebalanceo a pesos objetivo (idea portada de
 * Wealthfolio): superficie en /plan sobre el motor puro de
 * `data-engine/app/services/curva_paper_fire.py`.
 *
 * Encendido por defecto (orden de Nicolás, 2026-12-14: encender todo lo
 * seguro); interruptor de apagado de emergencia
 * `OBJETIVOS_FIRE_ENABLED=0` (o `false`/`off`). No es `NEXT_PUBLIC_*`:
 * la decisión se lee en el servidor, como `DIFERENCIADORES_P13_ENABLED`.
 * Es investigación con supuestos editables, no asesoramiento: los
 * supuestos van tras la (i) y ningún cálculo emite órdenes.
 */
export function isObjetivosFireEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    const valor = (env.OBJETIVOS_FIRE_ENABLED ?? '').trim().toLowerCase();
    return valor !== '0' && valor !== 'false' && valor !== 'off';
}
