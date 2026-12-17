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

export type SnapshotPart<S> = {
    tickers: readonly string[];
    part: SnapshotBatch<S> | null;
};

/** Como mergeSnapshotBatches, pero cada parte declara SUS tickers: un lote
 * reintentado en mitades ya no ocupa un único hueco de batchSize. */
export function mergeSnapshotParts<S>(
    parts: ReadonlyArray<SnapshotPart<S>>,
    normalize: (ticker: string) => string,
): { snapshots: Record<string, S>; unreadable: Set<string> } {
    const snapshots: Record<string, S> = {};
    const unreadable = new Set<string>();
    parts.forEach(({ tickers: batchTickers, part }) => {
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

export function mergeSnapshotBatches<S>(
    unique: readonly string[],
    batchSize: number,
    batches: ReadonlyArray<SnapshotBatch<S> | null>,
    normalize: (ticker: string) => string,
): { snapshots: Record<string, S>; unreadable: Set<string> } {
    return mergeSnapshotParts(
        batches.map((part, index) => ({
            tickers: unique.slice(index * batchSize, (index + 1) * batchSize),
            part,
        })),
        normalize,
    );
}

export type SnapshotPressure = { status: 429 | 503; retryAfter: string | null; retryAfterSeconds: number | null };

export type SnapshotRead<S> = { snapshots: Record<string, S>; unreadable: Set<string>; pressure: SnapshotPressure | null };

export function snapshotPressure(error: unknown): SnapshotPressure | null {
    if (!error || typeof error !== 'object' || !('statusCode' in error)) return null;
    const status = error.statusCode;
    const cause = 'cause' in error ? error.cause : null;
    const retryAfter = cause && typeof cause === 'object' && 'retryAfterSeconds' in cause ? cause.retryAfterSeconds : null;
    const retryAfterSeconds = typeof retryAfter === 'number' && Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null;
    const raw = cause && typeof cause === 'object' && 'retryAfter' in cause ? cause.retryAfter : null;
    return status === 429 || (status === 503 && retryAfterSeconds !== null)
        ? { status, retryAfter: typeof raw === 'string' ? raw : null, retryAfterSeconds } : null;
}

/**
 * Un lote grande que agota su presupuesto (timeout de 8 s sin reintento en
 * el cliente) marcaba NO legibles sus 50 empresas de golpe: el contador de
 * «Valorables» salía parcial aunque la mitad del lote cupiera de sobra en
 * el presupuesto. Reintento único partido en mitades SECUENCIALES dentro
 * del mismo hueco de concurrencia (nunca más lotes en vuelo que los que
 * ya había: el limitador del backend admite 4 y el front ya lanza 3).
 * Ante presión (429/503 con Retry-After) no se parte el lote (la
 * recuperación es por rondas, abajo), y un lote ya pequeño (la página
 * visible, 20) no se parte: su fallback es otro.
 */
export const SNAPSHOT_SPLIT_MIN_TICKERS = 26;

/**
 * Presión transitoria (503 del limitador de lotes en curso, Retry-After
 * corto) NO puede abandonar los lotes que aún no salieron: en frío, con
 * ~2.136 empresas con tesis (43 lotes lean), un 503 a mitad de camino
 * marcaba no legibles los ~13 lotes en cola (recuento parcial 1.500/2.136,
 * «Valorables 400*») aunque la presión durara 2 s y en caliente el conteo
 * completo fuera 560. Los lotes rechazados por presión o nunca despachados
 * se re-leen tras esperar el Retry-After, en rondas acotadas; solo si la
 * presión persiste (o pide esperar demasiado para un render) el resultado
 * se declara parcial con su presión, como antes.
 */
export const SNAPSHOT_PRESSURE_MAX_ROUNDS = 2;
export const SNAPSHOT_PRESSURE_MAX_WAIT_MS = 5_000;

export type SnapshotReadOptions = {
    /** Inyectable en tests: la espera real es el Retry-After acotado. */
    sleep?: (ms: number) => Promise<void>;
};

export async function readSnapshotBatches<S>(
    tickers: readonly string[], batchSize: number,
    fetchBatches: (tickers: readonly string[], batchSize: number, load: (batch: string[]) => Promise<SnapshotBatch<S> | null>) => Promise<Array<SnapshotBatch<S> | null>>,
    load: (batch: string[]) => Promise<SnapshotBatch<S>>,
    normalize: (ticker: string) => string,
    options: SnapshotReadOptions = {},
): Promise<SnapshotRead<S>> {
    const sleep = options.sleep ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
    const parts: Array<SnapshotPart<S>> = [];
    let pending: readonly string[] = tickers;
    let pressure: SnapshotPressure | null = null;

    for (let round = 0; ; round += 1) {
        // Tickers que esta ronda no leyó SOLO por presión (rechazados por el
        // limitador o nunca despachados): son los únicos re-leíbles. Un
        // timeout ya tuvo su reintento partido y un `missing` es definitivo.
        const pressured = new Set<string>();
        // Holder y no `let`: la presión se asigna dentro del closure de
        // fetchBatches y TS estrechaba la variable a null, dejando
        // pressure.retryAfterSeconds en never al salir de la ronda.
        const roundState: { pressure: SnapshotPressure | null } = { pressure: null };
        const batches = await fetchBatches(pending, batchSize, async (batch) => {
            if (roundState.pressure) {
                batch.forEach((ticker) => pressured.add(ticker));
                return null;
            }
            try {
                return await load(batch);
            } catch (error) {
                const found = snapshotPressure(error);
                if (found) {
                    roundState.pressure ??= found;
                    batch.forEach((ticker) => pressured.add(ticker));
                    return null;
                }
                if (batch.length < SNAPSHOT_SPLIT_MIN_TICKERS) return null;
                const mid = Math.ceil(batch.length / 2);
                const snapshots: Record<string, S> = {};
                const missing: string[] = [];
                for (const half of [batch.slice(0, mid), batch.slice(mid)]) {
                    if (roundState.pressure) {
                        missing.push(...half);
                        half.forEach((ticker) => pressured.add(ticker));
                        continue;
                    }
                    try {
                        const part = await load(half);
                        Object.assign(snapshots, part.snapshots);
                        for (const ticker of part.missing ?? []) {
                            if (ticker) missing.push(ticker);
                        }
                    } catch (halfError) {
                        const halfPressure = snapshotPressure(halfError);
                        if (halfPressure) {
                            roundState.pressure ??= halfPressure;
                            half.forEach((ticker) => pressured.add(ticker));
                        }
                        missing.push(...half);
                    }
                }
                return { snapshots, missing };
            }
        });
        batches.forEach((part, index) => {
            parts.push({ tickers: pending.slice(index * batchSize, (index + 1) * batchSize), part });
        });
        pressure = roundState.pressure;
        const retryAfterMs = pressure?.retryAfterSeconds != null
            ? Math.ceil(pressure.retryAfterSeconds * 1000)
            : null;
        if (!pressured.size || round >= SNAPSHOT_PRESSURE_MAX_ROUNDS
            || retryAfterMs === null || retryAfterMs > SNAPSHOT_PRESSURE_MAX_WAIT_MS) {
            break;
        }
        // Esperar lo que pide el backend (2 s el limitador de lotes) y
        // re-leer SOLO lo que la presión dejó sin leer, en el mismo orden.
        await sleep(retryAfterMs);
        pending = [...pressured];
        pressure = null;
    }

    const merged = mergeSnapshotParts(parts, normalize);
    // Un snapshot leído en una ronda de recuperación manda sobre el
    // «no legible» que la ronda presionada dejó para el mismo ticker.
    for (const ticker of Object.keys(merged.snapshots)) merged.unreadable.delete(ticker);
    return { ...merged, pressure };
}

export const VISIBLE_FALLBACK_BUDGET_MS = 2_500;
export const VISIBLE_FALLBACK_CONCURRENCY = 2;
export const VISIBLE_FALLBACK_MAX_READS = 4;

/** Recover only failed, visible tickers. The whole fallback shares one deadline. */
export async function recoverVisibleSnapshots<S extends { company: { ticker: string } }>(
    initial: { snapshots: Record<string, S>; unreadable: ReadonlySet<string>; pressure?: SnapshotPressure | null },
    visibleTickers: readonly string[],
    read: (ticker: string, signal: AbortSignal, timeoutMs: number) => Promise<S | null>,
): Promise<SnapshotRead<S>> {
    const normalize = (ticker: string) => ticker.trim().toUpperCase();
    const snapshots = { ...initial.snapshots };
    const unreadable = new Set(initial.unreadable);
    const candidates = [...new Set(visibleTickers.map(normalize))]
        .filter((ticker) => ticker && unreadable.has(ticker)).slice(0, VISIBLE_FALLBACK_MAX_READS);
    let pressure = initial.pressure ?? null;
    if (pressure || !candidates.length) return { snapshots, unreadable, pressure };

    const controller = new AbortController();
    const { signal } = controller;
    const deadline = performance.now() + VISIBLE_FALLBACK_BUDGET_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const budget = new Promise<void>((resolve) => {
        timer = setTimeout(() => { controller.abort(); resolve(); }, VISIBLE_FALLBACK_BUDGET_MS);
    });
    let next = 0;
    const worker = async () => {
        while (next < candidates.length && !signal.aborted && !pressure) {
            const remaining = Math.floor(deadline - performance.now());
            if (remaining < 1) break;
            const ticker = candidates[next++]!;
            try {
                const snapshot = await read(ticker, signal, remaining);
                if (!signal.aborted && performance.now() < deadline && snapshot &&
                    typeof snapshot.company?.ticker === 'string' && normalize(snapshot.company.ticker) === ticker) {
                    snapshots[ticker] = snapshot;
                    unreadable.delete(ticker);
                }
            } catch (error) {
                // Pressure stops new reads without discarding successes already in flight.
                pressure ??= snapshotPressure(error);
                // A failure is local to this card. The original unreadable state stays.
            }
        }
    };
    try {
        await Promise.race([budget, Promise.all(Array.from({ length: VISIBLE_FALLBACK_CONCURRENCY }, () => worker()))]);
    } finally {
        clearTimeout(timer);
    }
    return { snapshots, unreadable, pressure };
}
