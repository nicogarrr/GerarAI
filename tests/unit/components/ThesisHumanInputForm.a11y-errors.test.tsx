import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const submit = vi.fn();
vi.mock('@/lib/actions/research.actions', () => ({
    submitThesisHumanInput: (...args: unknown[]) => submit(...args),
}));

import ThesisHumanInputForm from '@/components/research/ThesisHumanInputForm';

function fillForm(value: string) {
    render(<ThesisHumanInputForm ticker="AAPL" />);
    fireEvent.click(screen.getByText('Aportar un supuesto humano'));
    fireEvent.change(screen.getByLabelText(/Clave del driver/), { target: { value: 'revenue' } });
    fireEvent.change(screen.getByLabelText(/Ejercicio fiscal/), { target: { value: '2027' } });
    fireEvent.change(screen.getByLabelText(/Valor/), { target: { value } });
    fireEvent.change(screen.getByLabelText(/Fuente o referencia/), { target: { value: 'Presentación Q4' } });
    fireEvent.change(screen.getByLabelText(/Justificación/), { target: { value: 'Guidance de la directiva' } });
    return screen.getByLabelText(/Valor/);
}
const save = () => fireEvent.click(screen.getByRole('button', { name: /Guardar supuesto/ }));

beforeEach(() => submit.mockReset());

describe('Supuesto humano: errores accesibles', () => {
    it.each([['no numérico', 'abc'], ['ambiguo', '1,234']])('un valor %s marca el campo, enlaza el aviso y le da el foco', async (_l, value) => {
        const input = fillForm(value);
        save();
        const alert = await screen.findByRole('alert');
        expect(input).toHaveAttribute('aria-invalid', 'true');
        expect(input.getAttribute('aria-describedby')).toBe(alert.id);
        expect(input).toHaveFocus();
        expect(submit).not.toHaveBeenCalled();
        expect(screen.getByLabelText(/Fuente o referencia/)).not.toHaveAttribute('aria-invalid');
    });

    it('al corregir el valor desaparecen marca y aviso', async () => {
        const input = fillForm('abc');
        save();
        await screen.findByRole('alert');
        fireEvent.change(input, { target: { value: '12' } });
        expect(input).not.toHaveAttribute('aria-invalid');
        expect(input).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('un rechazo del servidor avisa pero no marca el valor, y teclear no borra ese aviso', async () => {
        submit.mockRejectedValueOnce(new Error('No se pudo guardar.'));
        const input = fillForm('12');
        await act(async () => { save(); });
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('No se pudo guardar.');
        expect(input).not.toHaveAttribute('aria-invalid');
        expect(input).not.toHaveAttribute('aria-describedby');
        fireEvent.change(input, { target: { value: '13' } });
        expect(screen.getByRole('alert')).toHaveTextContent('No se pudo guardar.');
    });

    it('reenviar con valor válido tras un error limpia la marca', async () => {
        submit.mockResolvedValue(undefined);
        const input = fillForm('abc');
        save();
        await screen.findByRole('alert');
        fireEvent.change(input, { target: { value: '12' } });
        save();
        await waitFor(() => expect(submit).toHaveBeenCalledOnce());
        expect(input).not.toHaveAttribute('aria-invalid');
    });
});
