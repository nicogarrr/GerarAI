import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { InfoTip } from '@/components/ui/info-tip';

const label = 'Más información: Mes a mes';

function setup() {
    render(
        <div className="overflow-hidden">
            <button type="button">Fuera</button>
            <InfoTip label="Mes a mes">Metodología de prueba</InfoTip>
        </div>
    );
    return screen.getByRole('button', { name: label });
}

describe('InfoTip', () => {
    it('mantiene el foco y asocia el contenido al botón, fuera del panel que lo recortaba', async () => {
        const button = setup();
        expect(button).toHaveAttribute('aria-expanded', 'false');
        expect(screen.queryByText('Metodología de prueba')).not.toBeInTheDocument();
        button.focus();
        fireEvent.click(button);
        const content = await screen.findByRole('dialog', { name: label });
        expect(content).toHaveTextContent('Metodología de prueba');
        expect(content.closest('.overflow-hidden')).toBeNull();
        expect(button).toHaveAttribute('aria-expanded', 'true');
        expect(button).toHaveAttribute('aria-controls', content.id);
        expect(button).toHaveFocus();
        fireEvent.keyDown(button, { key: 'Escape' });
        await waitFor(() => expect(button).toHaveAttribute('aria-expanded', 'false'));
        expect(button).toHaveFocus();
    });

    it('permite leer el contenido largo con el teclado sin mover el foco', async () => {
        const button = setup();
        button.focus();
        fireEvent.click(button);
        const box = await screen.findByRole('dialog', { name: label });
        Object.defineProperties(box, { clientHeight: { value: 400 }, scrollHeight: { value: 1200 } });
        fireEvent.keyDown(button, { key: 'PageDown' });
        expect(box.scrollTop).toBeGreaterThan(0);
        fireEvent.keyDown(button, { key: 'PageUp' });
        expect(box.scrollTop).toBe(0);
        fireEvent.keyDown(button, { key: 'End' });
        expect(box.scrollTop).toBeGreaterThan(0);
        fireEvent.keyDown(button, { key: 'Home' });
        expect(box.scrollTop).toBe(0);
        expect(button).toHaveFocus();
    });

    it('hover no roba el foco ni queda fijado al salir; clic lo fija y otro clic cierra', async () => {
        const button = setup();
        const outside = screen.getByText('Fuera');
        outside.focus();
        fireEvent.mouseEnter(button);
        await waitFor(() => expect(screen.getByText('Metodología de prueba')).toBeVisible());
        expect(outside).toHaveFocus();
        fireEvent.mouseLeave(button);
        expect(button).toHaveAttribute('aria-expanded', 'false');
        fireEvent.mouseEnter(button);
        fireEvent.click(button);
        fireEvent.mouseLeave(button);
        expect(button).toHaveAttribute('aria-expanded', 'true');
        fireEvent.click(button);
        expect(button).toHaveAttribute('aria-expanded', 'false');
    });
});
