/**
 * Diferenciadores P13 (gemelo financiero, diario de decisiones, analista
 * crítico, detector de expectativas, mapa de dependencias, simulador del
 * pasado, radar de fundamentales, biblioteca, directivos, índices
 * personales, informe mensual e historial verificable).
 *
 * Los motores viven en `lib/diferenciadores/` como funciones puras sobre
 * datos que la app ya tiene (cartera, tesis, fundamentales): nunca inventan
 * cifras y devuelven `sin_datos` cuando la entrada no basta. La superficie
 * visible es /portfolio/laboratorio (hub Cartera), encendida por defecto:
 * los motores solo leen datos del propio usuario y no escriben en la
 * cartera. Interruptor de apagado de emergencia:
 * `DIFERENCIADORES_P13_ENABLED=0` (o `false`/`off`).
 *
 * No es `NEXT_PUBLIC_*`: la decisión se lee en el servidor, como
 * `PRICING_PAGE_ENABLED` (ver `lib/config/pricing.ts`).
 */
export function isDiferenciadoresP13Enabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    const valor = (env.DIFERENCIADORES_P13_ENABLED ?? '').trim().toLowerCase();
    return valor !== '0' && valor !== 'false' && valor !== 'off';
}
