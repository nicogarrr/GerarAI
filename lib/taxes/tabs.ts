/** Pestañas de /taxes. El orden es el que se pinta. */
export const TAX_TABS = ['resumen', 'irpf', 'modelo720', 'cosecha'] as const;

export type TaxTab = (typeof TAX_TABS)[number];

/** Cualquier valor ausente o desconocido cae en Resumen, nunca en una pestaña vacía. */
export function asTaxTab(raw: string | null | undefined): TaxTab {
    return TAX_TABS.includes(raw as TaxTab) ? (raw as TaxTab) : 'resumen';
}
