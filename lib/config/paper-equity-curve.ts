/**
 * Curva de capital de la cuenta demo (idea portada de PanWatch): evolución
 * del patrimonio simulado reconstruida desde el libro de operaciones.
 *
 * Encendida por defecto (orden de Nicolás, 2026-12-14: encender todo lo
 * seguro); interruptor de apagado de emergencia
 * `PAPER_EQUITY_CURVE_ENABLED=0` (o `false`/`off`). No es
 * `NEXT_PUBLIC_*`: la decisión se lee en el servidor, como
 * `DIFERENCIADORES_P13_ENABLED`, y solo se pide el historial completo
 * cuando la curva se va a pintar.
 */
export function isPaperEquityCurveEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    const valor = (env.PAPER_EQUITY_CURVE_ENABLED ?? '').trim().toLowerCase();
    return valor !== '0' && valor !== 'false' && valor !== 'off';
}
