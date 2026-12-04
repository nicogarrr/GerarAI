/**
 * Arranca `run` solo cuando se abre la puerta (abrir de nuevo no hace nada). Sirve para
 * serializar trabajo pesado detrás de otro: en /research la clasificación
 * diferida espera a los snapshots visibles en vez de competir con ellos (medido
 * en prod 4-dic-2026: el lote visible tardaba 4,3 s con la clasificación en
 * paralelo y 0,4-1,3 s solo). El resultado/rechazo de `run` llega por `promise`.
 */
export function afterGate<T>(run: () => Promise<T>): { promise: Promise<T>; open: () => void } {
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
        release = resolve;
    });
    const promise = gate.then(run);
    return {
        promise,
        // Resolver una promesa ya resuelta no hace nada: abrir varias veces es seguro.
        open: () => release(),
    };
}
