/** Distancia de edición con transposición de vecinas (OSA), cortada en limit + 1.
 *  Espejo de _osa_distance (data-engine/app/services/company_names.py): una
 *  sola definición de «errata pequeña» en toda la app. La usan el respaldo
 *  SEC y el buscador local BME. */
export function osaDistance(a: string, b: string, limit: number): number {
    if (Math.abs(a.length - b.length) > limit) return limit + 1;
    let prev2: number[] = [];
    let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
        const cur: number[] = [i, ...new Array<number>(b.length).fill(0)];
        for (let j = 1; j <= b.length; j++) {
            const cost = a[i - 1] === b[j - 1] ? 0 : 1;
            cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
            if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
                cur[j] = Math.min(cur[j], prev2[j - 2] + 1);
            }
        }
        if (Math.min(...cur) > limit) return limit + 1;
        prev2 = prev;
        prev = cur;
    }
    return prev[b.length];
}
