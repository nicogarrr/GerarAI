import { fireEvent, screen } from '@testing-library/react';

/** Abre el menú ⋯ de la primera fila que lo tenga cerrado y devuelve el elemento del menú. */
export async function menuItem(name: string | RegExp): Promise<HTMLElement> {
    const toggles = await screen.findAllByRole('button', { name: /^Acciones de / });
    const closed = toggles.find((toggle) => toggle.getAttribute('aria-expanded') === 'false');
    if (closed) fireEvent.click(closed);
    return screen.findByRole('menuitem', { name });
}

/** Espera a que cargue la lista (la fila con su menú ⋯). */
export async function loadedRows(): Promise<HTMLElement[]> {
    return screen.findAllByRole('button', { name: /^Acciones de / });
}

/** Despliega el detalle de la primera fila. */
export async function expandFirst(): Promise<void> {
    const rows = await screen.findAllByRole('button', { name: /^Ver detalle de / });
    fireEvent.click(rows[0]);
}
