import { fireEvent, screen } from '@testing-library/react';

/**
 * Las explicaciones y avisos de calendario/macro viven en la viñeta (i)
 * de cada sección (ruido fuera de la vista por defecto). En los tests se
 * abre pasando el ratón, como haría una persona, sin cerrar las demás.
 */
export function openInfoTips(): void {
    for (const button of screen.getAllByRole('button', { name: /Más información|More information/ })) {
        fireEvent.mouseEnter(button.parentElement ?? button);
    }
}

/** Abre solo la viñeta cuyo botón casa con el patrón (sección o evento). */
export function openInfoTip(name: RegExp): void {
    const button = screen.getByRole('button', { name });
    fireEvent.mouseEnter(button.parentElement ?? button);
}
