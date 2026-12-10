import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { useForm } from 'react-hook-form';

import { CountrySelectField } from '@/components/forms/CountrySelectField';

beforeAll(() => {
    Element.prototype.scrollIntoView = () => {};
});
afterEach(cleanup);

const Wrapper = ({ defaultValue = '', error }: { defaultValue?: string; error?: { type: string; message: string } }) => {
    const { control } = useForm({ defaultValues: { country: defaultValue } });
    return <CountrySelectField name="country" label="País" control={control} error={error} />;
};

describe('CountrySelectField + CountrySelectCommand (lote 48)', () => {
    it('pinta etiqueta, pista y placeholder; el combobox apunta a la pista', () => {
        render(<Wrapper />);
        expect(screen.getByText('País')).toBeTruthy();
        expect(screen.getByText('Te mostramos datos de mercado y noticias relevantes según tu país.')).toBeTruthy();
        const combo = screen.getByRole('combobox', { name: 'País' });
        expect(combo.textContent).toContain('Selecciona tu país…');
        expect(combo.getAttribute('aria-describedby')).toBe('country-hint');
        expect(combo.getAttribute('aria-invalid')).toBe('false');
    });

    it('con error: role=alert con el mensaje y el combobox apunta al error', () => {
        render(<Wrapper error={{ type: 'required', message: 'Por favor, selecciona país' }} />);
        expect(screen.getByRole('alert').textContent).toBe('Por favor, selecciona país');
        const combo = screen.getByRole('combobox', { name: 'País' });
        expect(combo.getAttribute('aria-describedby')).toBe('country-error');
        expect(combo.getAttribute('aria-invalid')).toBe('true');
    });

    it('con valor ES el gatillo muestra bandera y nombre en español', () => {
        render(<Wrapper defaultValue="ES" />);
        const combo = screen.getByRole('combobox', { name: 'País' });
        expect(combo.textContent).toContain('🇪🇸');
        expect(combo.textContent).toContain('España');
    });

    it('abrir, buscar «Alemania» y elegirla fija el valor en el formulario y cierra', async () => {
        render(<Wrapper />);
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const search = await screen.findByPlaceholderText('Buscar países…');
        fireEvent.change(search, { target: { value: 'Alemania' } });
        fireEvent.click(await screen.findByText('Alemania'));
        await waitFor(() => {
            expect(screen.getByRole('combobox', { name: 'País' }).textContent).toContain('Alemania');
        });
        expect(screen.queryByPlaceholderText('Buscar países…')).toBeNull();
    });

    it('buscar por codigo ISO («US») encuentra «Estados Unidos» (nombre via Intl.DisplayNames)', async () => {
        render(<Wrapper />);
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const search = await screen.findByPlaceholderText('Buscar países…');
        fireEvent.change(search, { target: { value: 'US' } });
        expect(await screen.findByText('Estados Unidos')).toBeTruthy();
    });

    it('busqueda sin coincidencias muestra el vaciado honesto', async () => {
        render(<Wrapper />);
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const search = await screen.findByPlaceholderText('Buscar países…');
        fireEvent.change(search, { target: { value: 'qqqqq' } });
        expect(await screen.findByText('No se ha encontrado ningún país.')).toBeTruthy();
    });

    it('sin Intl.DisplayNames conserva la etiqueta inglesa (fallback honesto)', () => {
        vi.stubGlobal('Intl', { ...Intl, DisplayNames: undefined });
        render(<Wrapper defaultValue="ES" />);
        expect(screen.getByRole('combobox', { name: 'País' }).textContent).toContain('Spain');
        vi.unstubAllGlobals();
    });

    it('si Intl.DisplayNames falla al construir o al nombrar, conserva la etiqueta inglesa', () => {
        vi.stubGlobal('Intl', { ...Intl, DisplayNames: class { constructor() { throw new Error('icu roto'); } } });
        const first = render(<Wrapper defaultValue="ES" />);
        expect(screen.getByRole('combobox', { name: 'País' }).textContent).toContain('Spain');
        first.unmount();
        vi.stubGlobal('Intl', { ...Intl, DisplayNames: class { of() { throw new Error('icu roto'); } } });
        render(<Wrapper defaultValue="ES" />);
        expect(screen.getByRole('combobox', { name: 'País' }).textContent).toContain('Spain');
        vi.unstubAllGlobals();
    });
});

describe('CountrySelectField (pins del auditor FAV)', () => {
    it('buscar por nombre INGLES («Spain») encuentra «España»', async () => {
        // Si `search` llevara solo la etiqueta española, este pin muere.
        render(<Wrapper />);
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const search = await screen.findByPlaceholderText('Buscar países…');
        fireEvent.change(search, { target: { value: 'Spain' } });
        expect(await screen.findByText('España')).toBeTruthy();
    });

    it('tras elegir y reabrir, el item seleccionado lleva la marca visible (opacity-100)', async () => {
        render(<Wrapper />);
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const search = await screen.findByPlaceholderText('Buscar países…');
        fireEvent.change(search, { target: { value: 'Alemania' } });
        fireEvent.click(await screen.findByText('Alemania'));
        await waitFor(() => {
            expect(screen.getByRole('combobox', { name: 'País' }).textContent).toContain('Alemania');
        });
        // Reabrir: la marca del elegido debe verse; la de otro item, no.
        // («Alemania» aparece dos veces: gatillo y opcion — se coge la opcion.)
        fireEvent.click(screen.getByRole('combobox', { name: 'País' }));
        const chosenMatches = await screen.findAllByText('Alemania');
        const chosenItem = chosenMatches.map((el) => el.closest('[cmdk-item]')).find(Boolean);
        expect(chosenItem?.querySelector('svg.opacity-100')).not.toBeNull();
        const other = await screen.findByText('España');
        const otherItem = other.closest('[cmdk-item]') ?? other.parentElement;
        expect(otherItem?.querySelector('svg.opacity-0')).not.toBeNull();
        expect(otherItem?.querySelector('svg.opacity-100')).toBeNull();
    });
});
