import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useForm, type FieldError } from 'react-hook-form';

import SelectField from '@/components/forms/SelectField';
import { LocaleProvider } from '@/lib/i18n/client';

const options = [{ value: 'es', label: 'España' }, { value: 'fr', label: 'Francia' }];

const onValid = vi.fn();
function Harness({ required, error }: { required?: boolean; error?: FieldError }) {
    const { control, handleSubmit, formState } = useForm<{ country: string }>({ defaultValues: { country: '' } });
    return (
        <LocaleProvider locale="en">
            <form onSubmit={handleSubmit(onValid)}>
                <SelectField
                    name="country" label="Country" placeholder="Pick one" options={options}
                    // eslint-disable-next-line @typescript-eslint/no-explicit-any
                    control={control as any} required={required}
                    error={error ?? (formState.errors.country as FieldError | undefined)}
                />
                <button type="submit">go</button>
            </form>
        </LocaleProvider>
    );
}

describe('SelectField', () => {
    beforeEach(() => { onValid.mockReset(); });
    it('opcional: sin asterisco ni aria-required y etiquetado al trigger', () => {
        render(<Harness />);
        const trigger = screen.getByRole('combobox', { name: 'Country' });
        expect(trigger).toHaveAttribute('aria-required', 'false');
        expect(trigger).toHaveAttribute('aria-invalid', 'false');
        expect(trigger).not.toHaveAttribute('aria-describedby');
        expect(screen.getByText('Pick one')).toBeInTheDocument();
        expect(screen.queryByText('*')).toBeNull();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('obligatorio: asterisco oculto a lectores y aria-required', () => {
        render(<Harness required />);
        expect(screen.getByRole('combobox', { name: /Country/ })).toHaveAttribute('aria-required', 'true');
        expect(screen.getByText('*')).toHaveAttribute('aria-hidden', 'true');
    });

    it('con error: aria-invalid, alerta y aria-describedby apuntando a ella', () => {
        render(<Harness error={{ type: 'required', message: 'Bad value' }} />);
        const trigger = screen.getByRole('combobox');
        const alert = screen.getByRole('alert');
        expect(alert).toHaveTextContent('Bad value');
        expect(trigger).toHaveAttribute('aria-invalid', 'true');
        expect(trigger).toHaveAttribute('aria-describedby', alert.id);
    });

    it('enviar vacío siendo obligatorio muestra el mensaje con la etiqueta en minúsculas', async () => {
        render(<Harness required />);
        fireEvent.click(screen.getByRole('button', { name: 'go' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Please select country'));
    });

    it('enviar vacío siendo opcional no da error', async () => {
        render(<Harness />);
        fireEvent.click(screen.getByRole('button', { name: 'go' }));
        await waitFor(() => expect(onValid).toHaveBeenCalledOnce());
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
