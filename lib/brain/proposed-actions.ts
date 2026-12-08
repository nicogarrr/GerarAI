// Acciones propuestas del cerebro: la etiqueta viene del backend
// (`ChatResponse.proposed_actions`) y el destino, de
// `proposed_action_targets` (misma etiqueta). Una acción solo es clicable
// si su destino es válido; si no, se muestra como texto. Nunca se construye
// un destino en el cliente a partir de la etiqueta: adivinar una ruta desde
// texto libre es como se cuelan los botones muertos.

export type PanelActionId = 'focus-ticker';

export type ProposedActionTarget = {
    label: string;
    href?: string | null;
    panel_action?: PanelActionId | null;
};

export type ProposedActionItem = {
    label: string;
    /** Ruta interna de la app (navegación real) o null. */
    href: string | null;
    /** Acción local del panel o null. */
    panelAction: PanelActionId | null;
};

/** Solo rutas internas relativas: nada de `//`, esquemas ni espacios. */
export function isInternalHref(href: unknown): href is string {
    return (
        typeof href === 'string' &&
        href.startsWith('/') &&
        !href.startsWith('//') &&
        !href.includes('\\') &&
        !/\s/.test(href)
    );
}

function isPanelAction(value: unknown): value is PanelActionId {
    return value === 'focus-ticker';
}

/**
 * Une etiquetas y destinos por etiqueta exacta. Las etiquetas sin destino
 * válido quedan como texto (sin href ni panelAction); los destinos cuya
 * etiqueta no está en `actions` se descartan: la lista de etiquetas manda.
 */
export function resolveProposedActions(
    actions: readonly string[],
    targets: readonly ProposedActionTarget[] | null | undefined,
): ProposedActionItem[] {
    const byLabel = new Map<string, ProposedActionTarget>();
    for (const target of targets ?? []) {
        if (typeof target?.label !== 'string' || !target.label) continue;
        if (!byLabel.has(target.label)) byLabel.set(target.label, target);
    }
    return actions
        .filter((label): label is string => typeof label === 'string' && label.length > 0)
        .map((label) => {
            const target = byLabel.get(label);
            return {
                label,
                href: target && isInternalHref(target.href) ? target.href : null,
                panelAction: target && isPanelAction(target.panel_action) ? target.panel_action : null,
            };
        });
}
