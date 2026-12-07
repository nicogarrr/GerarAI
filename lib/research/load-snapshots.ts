/**
 * Mezcla los resultados por lote de snapshots (completo o lean) en
 * `{ snapshots, unreadable }`. Lógica pura y testeable en node.
 *
 * Un ticker pedido que NO aparece ni en `snapshots` ni en `missing` de un lote
 * leído (respuesta incompleta) se declara no legible: nunca se da por «sin
 * snapshot» ni se fabrica uno. Un lote fallido (null) marca todos sus tickers.
 */
export type SnapshotBatch<S> = {
    snapshots: Record<string, S>;
    missing?: ReadonlyArray<string | null | undefined>;
};

export function mergeSnapshotBatches<S>(
    unique: readonly string[],
    batchSize: number,
    batches: ReadonlyArray<SnapshotBatch<S> | null>,
    normalize: (ticker: string) => string,
): { snapshots: Record<string, S>; unreadable: Set<string> } {
    const snapshots: Record<string, S> = {};
    const unreadable = new Set<string>();
    batches.forEach((part, index) => {
        const batchTickers = unique.slice(index * batchSize, (index + 1) * batchSize);
        if (part === null) {
            batchTickers.forEach((ticker) => unreadable.add(ticker));
            return;
        }
        const received = new Set<string>();
        for (const [ticker, snapshot] of Object.entries(part.snapshots)) {
            const key = normalize(ticker);
            snapshots[key] = snapshot;
            received.add(key);
        }
        for (const ticker of part.missing ?? []) {
            if (!ticker) continue;
            const key = normalize(ticker);
            unreadable.add(key);
            received.add(key);
        }
        batchTickers.filter((ticker) => !received.has(ticker)).forEach((ticker) => unreadable.add(ticker));
    });
    return { snapshots, unreadable };
}
