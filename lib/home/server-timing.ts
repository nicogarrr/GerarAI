/**
 * Cabecera `Server-Timing` de los route handlers del inicio (app/api/home/*).
 *
 * Solo observabilidad: mide cuanto tarda cada tramo de la peticion en el
 * servidor Next (auth vs lectura de datos) para separar, con numeros de prod,
 * si los segundos de una seccion son la sesion (better-auth/Atlas), el
 * backend Python o la propia cola de Next. No cambia ni el cuerpo ni el
 * estado de ninguna respuesta. Solo expone duraciones en ms (sin datos del
 * usuario ni de la consulta) y el navegador las lee en
 * `PerformanceResourceTiming.serverTiming`.
 */
export type ServerTimer = {
    /** Ejecuta `fn`, anota su duracion con `name` y devuelve su resultado (o relanza su error). */
    measure<T>(name: string, fn: () => Promise<T>): Promise<T>;
    /**
     * Anota con `name` el tiempo desde la ultima marca (o desde la creacion).
     * Para tramos que no se pueden envolver en una funcion: el guard
     * scripts/api-routes-auth-guard.test.ts exige el literal
     * `await requireAuthenticatedUser()` en cada route handler.
     */
    lap(name: string): void;
    /** Valor de la cabecera `Server-Timing` con los tramos medidos y el total desde la creacion. */
    header(): string;
};

const METRIC_NAME = /^[a-z][a-z0-9-]*$/;

export function createServerTimer(now: () => number = () => performance.now()): ServerTimer {
    const start = now();
    const entries: Array<[string, number]> = [];
    let lastMark = start;
    const assertName = (name: string) => {
        if (!METRIC_NAME.test(name)) throw new Error(`invalid Server-Timing metric name: ${name}`);
    };
    return {
        async measure<T>(name: string, fn: () => Promise<T>): Promise<T> {
            assertName(name);
            const t0 = now();
            try {
                return await fn();
            } finally {
                entries.push([name, now() - t0]);
            }
        },
        lap(name: string): void {
            assertName(name);
            const t = now();
            entries.push([name, t - lastMark]);
            lastMark = t;
        },
        header(): string {
            const parts = entries.map(([name, ms]) => `${name};dur=${ms.toFixed(1)}`);
            parts.push(`total;dur=${(now() - start).toFixed(1)}`);
            return parts.join(', ');
        },
    };
}
