/**
 * Inicio configurable: qué bloques se ven, en qué orden y con qué vista.
 *
 * La preferencia se guarda POR USUARIO en el servidor (campo `homeLayout`
 * del documento de usuario, como `tradingHorizon`/`benchmarkPreference`),
 * así que sigue a la cuenta entre dispositivos; sin preferencia guardada
 * se pinta el orden de siempre. Se persiste como spec compacta de una
 * línea (`v1:<vista>:<orden>:<ocultos>`, un código por bloque) para que
 * quepa en el límite de campos de perfil y se pueda validar entera antes
 * de guardarla: nada de JSON libre en el documento del usuario. El quinto
 * segmento (opcional) guarda los bloques a media anchura en pantallas
 * grandes: sin él, la spec es byte a byte la de siempre.
 *
 * Módulo puro (sin alias `@/`): lo usan el servidor (validar al guardar,
 * resolver la sesión) y el cliente (panel de personalización).
 */

export const HOME_BLOCKS = [
    'today',
    'market',
    'portfolio',
    'onboarding',
    'attention',
    'alerts',
    'calendar',
    'watchlist',
    'opportunities',
    'news',
] as const;
export type HomeBlock = (typeof HOME_BLOCKS)[number];

/** Código de un carácter por bloque en la spec persistida. */
const BLOCK_CODES: Record<HomeBlock, string> = {
    today: 't',
    market: 'm',
    portfolio: 'p',
    onboarding: 's',
    attention: 'a',
    alerts: 'l',
    calendar: 'c',
    watchlist: 'w',
    opportunities: 'o',
    news: 'n',
};
const CODE_TO_BLOCK = new Map<string, HomeBlock>(
    HOME_BLOCKS.map((block) => [BLOCK_CODES[block], block]),
);

export const HOME_VIEWS = ['completa', 'cartera', 'mercado', 'decisiones', 'minima', 'personalizada'] as const;
export type HomeView = (typeof HOME_VIEWS)[number];
/** Vistas con preset propio; «personalizada» es lo que el usuario tocó. */
export type HomePresetView = Exclude<HomeView, 'personalizada'>;

export interface HomeLayout {
    view: HomeView;
    /** Todos los bloques, visibles u ocultos, en el orden elegido. */
    order: HomeBlock[];
    hidden: HomeBlock[];
    /** Bloques a media anchura (widget) en pantallas grandes; resto, completa. */
    half?: HomeBlock[];
}

/**
 * Inicio por defecto sin preferencia guardada: vista minima enfocada
 * (hoy, cartera y alertas), no los diez bloques apilados duplicando
 * Cartera/Watchlist/Noticias en la primera pantalla. «Completa» sigue
 * existiendo como preset en Personalizar y quien ya guardo una vista
 * no se ve afectado.
 */
export const DEFAULT_HOME_LAYOUT: HomeLayout = {
    view: 'minima',
    order: ['today', 'portfolio', 'alerts', 'watchlist', 'market', 'calendar', 'opportunities', 'news', 'attention', 'onboarding'],
    hidden: ['watchlist', 'market', 'calendar', 'opportunities', 'news', 'attention', 'onboarding'],
    half: [],
};

const PRESETS: Record<HomePresetView, { order: HomeBlock[]; hidden: HomeBlock[] }> = {
    completa: { order: [...HOME_BLOCKS], hidden: [] },
    cartera: {
        order: ['today', 'portfolio', 'alerts', 'attention', 'watchlist', 'news', 'market', 'calendar', 'opportunities', 'onboarding'],
        hidden: ['market', 'calendar', 'opportunities', 'onboarding'],
    },
    mercado: {
        order: ['today', 'market', 'watchlist', 'opportunities', 'calendar', 'news', 'alerts', 'portfolio', 'attention', 'onboarding'],
        hidden: ['onboarding'],
    },
    decisiones: {
        order: ['today', 'attention', 'alerts', 'calendar', 'opportunities', 'portfolio', 'watchlist', 'market', 'news', 'onboarding'],
        hidden: ['market', 'news', 'onboarding'],
    },
    minima: {
        order: ['today', 'portfolio', 'alerts', 'watchlist', 'market', 'calendar', 'opportunities', 'news', 'attention', 'onboarding'],
        hidden: ['watchlist', 'market', 'calendar', 'opportunities', 'news', 'attention', 'onboarding'],
    },
};

export function homePresetLayout(view: HomePresetView): HomeLayout {
    const preset = PRESETS[view];
    return { view, order: [...preset.order], hidden: [...preset.hidden], half: [] };
}

function sameBlocks(a: readonly HomeBlock[], b: readonly HomeBlock[]): boolean {
    return a.length === b.length && a.every((block, index) => block === b[index]);
}

/** Si el orden/ocultos coinciden con un preset, la vista ES ese preset. */
function viewFor(order: HomeBlock[], hidden: HomeBlock[], half: HomeBlock[]): HomeView {
    // Un preset no tiene medias anchuras: tocar la anchura ya es personalizar.
    if (half.length > 0) return 'personalizada';
    for (const view of Object.keys(PRESETS) as HomePresetView[]) {
        const preset = PRESETS[view];
        if (sameBlocks(order, preset.order) && sameBlocks(
            [...hidden].sort((x, y) => order.indexOf(x) - order.indexOf(y)),
            [...preset.hidden].sort((x, y) => preset.order.indexOf(x) - preset.order.indexOf(y)),
        )) return view;
    }
    return 'personalizada';
}

function normalize(order: HomeBlock[], hidden: HomeBlock[], half: HomeBlock[] = []): HomeLayout {
    const seen = new Set<HomeBlock>();
    const fullOrder = [...order, ...HOME_BLOCKS].filter((block) => {
        if (seen.has(block)) return false;
        seen.add(block);
        return true;
    });
    const hiddenSet = new Set(hidden);
    // Nunca todo oculto: un Inicio vacío sin salida no es una vista.
    if (fullOrder.every((block) => hiddenSet.has(block))) hiddenSet.delete(fullOrder[0]);
    const normalizedHidden = fullOrder.filter((block) => hiddenSet.has(block));
    const halfSet = new Set(half);
    const normalizedHalf = fullOrder.filter((block) => halfSet.has(block));
    return { view: viewFor(fullOrder, normalizedHidden, normalizedHalf), order: fullOrder, hidden: normalizedHidden, half: normalizedHalf };
}

export function serializeHomeLayout(layout: HomeLayout): string {
    const normalized = normalize(layout.order, layout.hidden, layout.half);
    const codes = (blocks: HomeBlock[]) => blocks.map((block) => BLOCK_CODES[block]).join('');
    const base = `v1:${normalized.view}:${codes(normalized.order)}:${codes(normalized.hidden)}`;
    // Sin medias anchuras la spec no cambia: las guardadas antes se releen
    // igual y una vuelta atrás del código no pierde la preferencia.
    return normalized.half && normalized.half.length > 0 ? `${base}:${codes(normalized.half)}` : base;
}

/**
 * Lee la spec guardada. Null si no hay preferencia o no se puede leer
 * (versión desconocida, vista o código inventados): quien llama pinta el
 * orden por defecto, nunca un Inicio a medias. Los bloques que falten en
 * el orden (añadidos después de guardar la preferencia) se suman al final
 * visibles, para que una novedad no nazca oculta por una spec antigua.
 */
export function parseHomeLayout(spec: unknown): HomeLayout | null {
    if (typeof spec !== 'string') return null;
    const parts = spec.trim().split(':');
    if ((parts.length !== 4 && parts.length !== 5) || parts[0] !== 'v1') return null;
    if (!(HOME_VIEWS as readonly string[]).includes(parts[1])) return null;
    const decode = (codes: string): HomeBlock[] | null => {
        const blocks: HomeBlock[] = [];
        for (const code of codes) {
            const block = CODE_TO_BLOCK.get(code);
            if (!block) return null;
            if (!blocks.includes(block)) blocks.push(block);
        }
        return blocks;
    };
    const order = decode(parts[2]);
    const hidden = decode(parts[3]);
    const half = parts.length === 5 ? decode(parts[4]) : [];
    if (!order || !hidden || !half || order.length === 0) return null;
    const layout = normalize(order, hidden, half);
    // La vista guardada manda si es un preset y coincide; si el usuario
    // tocó algo, normalize ya la resolvió (preset coincidente o
    // personalizada). Una spec manipulada no puede declarar «completa»
    // con bloques ocultos.
    return layout;
}

export function isDefaultHomeLayout(layout: HomeLayout): boolean {
    return layout.view === DEFAULT_HOME_LAYOUT.view
        && sameBlocks(layout.order, DEFAULT_HOME_LAYOUT.order)
        && sameBlocks(layout.hidden, DEFAULT_HOME_LAYOUT.hidden)
        && (layout.half ?? []).length === 0;
}

export function visibleHomeBlocks(layout: HomeLayout): HomeBlock[] {
    const hidden = new Set(layout.hidden);
    return layout.order.filter((block) => !hidden.has(block));
}

/** Muestra u oculta un bloque; el último visible no se puede ocultar. */
export function toggleHomeBlock(layout: HomeLayout, block: HomeBlock): HomeLayout {
    const hidden = new Set(layout.hidden);
    if (hidden.has(block)) {
        hidden.delete(block);
    } else {
        if (visibleHomeBlocks(layout).length <= 1) return layout;
        hidden.add(block);
    }
    return normalize(layout.order, [...hidden], layout.half);
}

/**
 * Mueve un bloque un puesto VISIBLE arriba (-1) o abajo (+1); en el borde
 * visible, nada. Intercambiar con el vecino en `order` cuando ese vecino
 * está oculto no cambiaba nada en pantalla: el usuario pulsaba «subir» en
 * su centro de decisiones y el bloque no se movía (el intercambio era con
 * un bloque invisible). Se salta a los ocultos hasta el siguiente visible.
 */
export function moveHomeBlock(layout: HomeLayout, block: HomeBlock, direction: -1 | 1): HomeLayout {
    const index = layout.order.indexOf(block);
    if (index < 0) return layout;
    const hidden = new Set(layout.hidden);
    let target = index + direction;
    while (target >= 0 && target < layout.order.length && hidden.has(layout.order[target])) {
        target += direction;
    }
    if (target < 0 || target >= layout.order.length) return layout;
    const order = [...layout.order];
    [order[index], order[target]] = [order[target], order[index]];
    return normalize(order, layout.hidden, layout.half);
}

/** ¿El bloque va a media anchura (widget) en pantallas grandes? */
export function isHomeBlockHalfWidth(layout: HomeLayout, block: HomeBlock): boolean {
    return (layout.half ?? []).includes(block);
}

/** Alterna un bloque entre anchura completa y media anchura. */
export function toggleHomeBlockWidth(layout: HomeLayout, block: HomeBlock): HomeLayout {
    const half = new Set(layout.half ?? []);
    if (half.has(block)) half.delete(block);
    else half.add(block);
    return normalize(layout.order, layout.hidden, [...half]);
}
