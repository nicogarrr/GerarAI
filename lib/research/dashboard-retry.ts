/**
 * Un fallo transitorio del motor al entrar (arranque en frío, 502 de unos
 * segundos) no declara «motor desconectado»: se reintenta UNA vez en
 * servidor antes de pintar el panel offline, que era lo que el usuario veía
 * al entrar para luego recuperarse solo con el auto-retry del cliente.
 * Solo reintenta errores que el llamante clasifica como motor no disponible;
 * el resto se propaga tal cual.
 */
export async function retryOnceOnUnavailable<T>(
    load: () => Promise<T>,
    isUnavailable: (error: unknown) => boolean,
    delayMs = 1_500,
    sleep: (ms: number) => Promise<void> = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
): Promise<T> {
    try {
        return await load();
    } catch (error) {
        if (!isUnavailable(error)) throw error;
        await sleep(delayMs);
        return load();
    }
}
