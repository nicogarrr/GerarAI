/**
 * Curva de capital de la cuenta demo (idea portada de PanWatch): evolución
 * del patrimonio simulado reconstruida desde el libro de operaciones.
 *
 * Apagada por defecto: solo se muestra con `PAPER_EQUITY_CURVE_ENABLED=1`.
 * No es `NEXT_PUBLIC_*`: la decisión se lee en el servidor, como
 * `PRICING_PAGE_ENABLED` (ver `lib/config/pricing.ts`), y con el flag
 * apagado la página ni siquiera pide el historial completo.
 */
export function isPaperEquityCurveEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return (env.PAPER_EQUITY_CURVE_ENABLED ?? '').trim() === '1';
}
