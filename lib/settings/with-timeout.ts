/**
 * Techo de espera para las lecturas de Ajustes.
 *
 * Las lecturas van al backend con researchRequest: 15 s de timeout propio
 * MÁS un reintento automático tras timeout (hasta 15 s + 1 s + 8 s = 24 s
 * por llamada). El índice de Ajustes pedía las 4 en paralelo y se quedaba
 * ~30 s esperando para acabar pintando «No disponible ahora» en las 4
 * tarjetas (vivo 11-dic-2026, ventana de degradación del motor 16:12–16:22).
 *
 * Aquí no se acorta el presupuesto del backend: se deja de esperar a los
 * 10 s y se degrada a null, que cada página ya pinta como «No disponible»
 * con su reintento. El reintento del usuario (segundo intento) ya encuentra
 * el motor caliente. La promesa original sigue su curso en el servidor;
 * quien llama le pone su propio .catch(() => null), así que no hay
 * rechazo sin gestionar.
 */
export const SETTINGS_READ_TIMEOUT_MS = 10_000;

export async function withSettingsTimeout<T>(
  promise: Promise<T | null>,
  ms: number = SETTINGS_READ_TIMEOUT_MS,
): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      promise,
      new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
      }),
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}
