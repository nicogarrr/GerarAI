import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { CustomMetricFields } from '@/components/screeners/FilterFields';

function renderFields() {
    return render(
        <form>
            <CustomMetricFields
                availableMetrics={['roic', 'roa', 'roe', 'wacc', 'free_cash_flow', 'revenue', 'net_debt', 'ebitda']}
                customMetrics={[{ metric_key: 'mi_metrica', name: 'Mi métrica', unit: 'decimal' }]}
            />
        </form>,
    );
}

describe('CustomMetricFields: columna calculada segura', () => {
    it('una plantilla rellena el cálculo y se valida al momento', () => {
        renderFields();
        fireEvent.click(screen.getByRole('button', { name: /Exceso sobre el coste de capital/ }));
        const formula = screen.getByLabelText(/Cálculo/) as HTMLInputElement;
        expect(formula.value).toBe('roic - wacc');
        expect(screen.getByText(/Fórmula válida\. Usa:/)).toBeInTheDocument();
        expect(formula.validity.customError).toBe(false);
    });

    it('una fórmula inválida avisa y bloquea el envío', () => {
        renderFields();
        const formula = screen.getByLabelText(/Cálculo/) as HTMLInputElement;
        fireEvent.change(formula, { target: { value: 'sqrt(roic)' } });
        expect(screen.getByText(/solo min, max y abs/)).toBeInTheDocument();
        expect(formula.validity.customError).toBe(true);
        fireEvent.change(formula, { target: { value: 'roic - roa' } });
        expect(formula.validity.customError).toBe(false);
    });

    it('insertar una métrica la añade sin teclear la clave', () => {
        renderFields();
        const formula = screen.getByLabelText(/Cálculo/) as HTMLInputElement;
        fireEvent.change(formula, { target: { value: 'roic' } });
        fireEvent.change(screen.getByLabelText('Insertar métrica'), { target: { value: 'wacc' } });
        expect(formula.value).toBe('roic - wacc');
    });

    it('un identificador que ya es una métrica no tapa la original', () => {
        renderFields();
        const key = screen.getByLabelText(/Identificador/) as HTMLInputElement;
        fireEvent.change(key, { target: { value: 'roic' } });
        expect(screen.getByText(/ya es una métrica/)).toBeInTheDocument();
        expect(key.validity.customError).toBe(true);
        fireEvent.change(key, { target: { value: 'mi_metrica' } });
        expect(key.validity.customError).toBe(true);
        fireEvent.change(key, { target: { value: 'roic_spread' } });
        expect(key.validity.customError).toBe(false);
    });
});
