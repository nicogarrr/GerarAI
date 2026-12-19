/**
 * Estado de lectura de la lista de reglas en la URL (?q=&filter=&open=&groups=).
 *
 * Codificación ÚNICA: cada id se codifica una vez y los ids se separan
 * con comas literales, así que la lectura parte el valor CRUDO por las
 * comas antes de decodificar (un id con coma viaja como %2C y no se
 * confunde con el separador). Antes se codificaba cada id y luego
 * URLSearchParams volvía a codificar el % al serializar: la URL salía
 * doble codificada (open=group%253ABRK%252FB) y un enlace compartido
 * con un % suelto (?open=%zz) hacía lanzar decodeURIComponent al
 * montar la lista, tumbando la pantalla entera. Aquí ningún % inválido
 * lanza: se conserva tal cual y simplemente no coincide con ninguna
 * fila. Los enlaces antiguos doble codificados se siguen leyendo: si
 * al decodificar una vez aún queda una secuencia %XX que venía de un
 * %25, se decodifica la segunda vez.
 *
 * Módulo puro (sin alias ni APIs de navegador): lo usa AlertsList y el
 * guard de `node --test`.
 */
export type AlertListUrlState = {
    query: string;
    filter: string;
    openRows: Set<string>;
    openGroups: Set<string>;
};

const MANAGED = ['q', 'filter', 'open', 'groups'] as const;

function safeDecode(value: string): string {
    try {
        return decodeURIComponent(value);
    } catch {
        return value;
    }
}

/** q/filter siguen la semántica de URLSearchParams: '+' es un espacio. */
function decodeParam(value: string): string {
    return safeDecode(value.replace(/\+/g, ' '));
}

function decodeId(raw: string): string {
    const once = safeDecode(raw);
    // Enlace heredado doble codificado: el % de la secuencia interior
    // viajaba como %25. Un id nuevo con un % literal viaja como %25 a
    // secas (sin secuencia %XX tras decodificar) y no se toca dos veces.
    return raw.includes('%25') && /%[0-9a-fA-F]{2}/.test(once)
        ? safeDecode(once)
        : once;
}

function rawPairs(search: string): Array<[string, string]> {
    const body = search.startsWith('?') ? search.slice(1) : search;
    if (!body) return [];
    return body.split('&').filter(Boolean).map((pair) => {
        const eq = pair.indexOf('=');
        return eq === -1
            ? [decodeParam(pair), ''] as [string, string]
            : [decodeParam(pair.slice(0, eq)), pair.slice(eq + 1)] as [string, string];
    });
}

export function parseAlertListUrlState(search: string): AlertListUrlState {
    const first = new Map<string, string>();
    for (const [key, value] of rawPairs(search)) {
        if (!first.has(key)) first.set(key, value);
    }
    const ids = (name: string) => new Set(
        (first.get(name) ?? '').split(',').map(decodeId).filter(Boolean),
    );
    return {
        query: decodeParam(first.get('q') ?? ''),
        filter: decodeParam(first.get('filter') ?? ''),
        openRows: ids('open'),
        openGroups: ids('groups'),
    };
}

/**
 * Reescribe solo los parámetros gestionados y conserva el resto de la
 * URL tal cual llegó (symbol/type/value del alta, expanded…), sin
 * recodificarlos. Devuelve '' o '?…' listo para replaceState.
 */
export function serializeAlertListUrlState(
    search: string,
    state: { query: string; filter: string; openRows: ReadonlySet<string>; openGroups: ReadonlySet<string> },
): string {
    const body = search.startsWith('?') ? search.slice(1) : search;
    const kept = body
        ? body.split('&').filter((pair) => {
            if (!pair) return false;
            const eq = pair.indexOf('=');
            const key = decodeParam(eq === -1 ? pair : pair.slice(0, eq));
            return !(MANAGED as readonly string[]).includes(key);
        })
        : [];
    const put = (name: string, value: string) => {
        if (value) kept.push(`${name}=${value}`);
    };
    put('q', encodeURIComponent(state.query.trim()));
    // El defecto es «accionables»: se omite; «todas» sí viaja en la URL
    // para que un enlace compartido no vuelva al defecto al recargar.
    put('filter', state.filter && state.filter !== 'actionable' ? encodeURIComponent(state.filter) : '');
    put('open', [...state.openRows].map(encodeURIComponent).join(','));
    put('groups', [...state.openGroups].map(encodeURIComponent).join(','));
    return kept.length ? `?${kept.join('&')}` : '';
}
