/**
 * Objetivos FIRE y rebalanceo a pesos objetivo (idea portada de
 * Wealthfolio): superficie en /plan sobre el motor puro de
 * `data-engine/app/services/curva_paper_fire.py`.
 *
 * Apagado por defecto: solo se muestra con `OBJETIVOS_FIRE_ENABLED=1`
 * (o `true`, como el motor). No es `NEXT_PUBLIC_*`: la decisión se lee en
 * el servidor, como `PRICING_PAGE_ENABLED` (ver `lib/config/pricing.ts`).
 * Es investigación con supuestos editables, no asesoramiento: los
 * supuestos van tras la (i) y ningún cálculo emite órdenes.
 */
export function isObjetivosFireEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    const valor = (env.OBJETIVOS_FIRE_ENABLED ?? '').trim().toLowerCase();
    return valor === '1' || valor === 'true';
}
