import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MutationForm } from '@/components/forms/MutationForm';

import { CriterionFields, CustomMetricFields, DirectionToggle, FormulaField, RankingFields } from '@/components/screeners/FilterFields';

describe('MetricPicker obligatorio: validación visible', () => {
    it('al fallar la validación, el aviso sale junto al botón visible y este recibe el foco', () => {
        render(
            <form onSubmit={(event) => event.preventDefault()}>
                <CriterionFields availableMetrics={['roic']} customMetrics={[]} number={1} required />
            </form>,
        );
        const hidden = document.querySelector('input[name="left"]');
        expect(hidden).not.toBeNull();
        fireEvent.invalid(hidden as Element);
        const combo = screen.getByRole('combobox');
        expect(combo).toHaveAttribute('aria-invalid', 'true');
        const alert = screen.getByRole('alert');
        expect(alert).toHaveTextContent('Elige una métrica para ejecutar el filtro.');
        expect(combo).toHaveAttribute('aria-describedby', alert.id);
        expect(combo).toHaveFocus();
    });

    it('elegir una métrica tras el aviso lo retira y limpia aria-invalid', async () => {
        render(<CriterionFields availableMetrics={['roic']} customMetrics={[]} number={1} required />);
        fireEvent.invalid(document.querySelector('input[name="left"]') as Element);
        expect(screen.getByRole('alert')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('combobox'));
        fireEvent.click(await screen.findByText('ROIC'));
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByRole('combobox')).not.toHaveAttribute('aria-invalid');
    });

    it('sin gesto de validación no hay aviso ni aria-invalid', () => {
        render(<CriterionFields availableMetrics={['roic']} customMetrics={[]} number={1} required />);
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByRole('combobox')).not.toHaveAttribute('aria-invalid');
    });

    it('sin métricas disponibles el desplegable muestra la nota y se oculta al buscar', async () => {
        render(<CriterionFields availableMetrics={[]} customMetrics={[]} number={1} />);
        fireEvent.click(screen.getByRole('combobox'));
        expect(await screen.findByText('No hay métricas disponibles. Puedes crear una fórmula.')).toBeInTheDocument();
        fireEvent.change(screen.getByPlaceholderText('Buscar métrica'), { target: { value: 'roic' } });
        expect(screen.queryByText('No hay métricas disponibles. Puedes crear una fórmula.')).not.toBeInTheDocument();
    });

    it('comparar con otra métrica muestra el segundo selector', () => {
        render(<CriterionFields availableMetrics={['roic', 'roe']} customMetrics={[]} initialRight='roe' number={1} />);
        expect(screen.getAllByRole('combobox')).toHaveLength(2);
        expect(screen.getByText('Otra métrica')).toBeInTheDocument();
    });

    it('fórmula libre: se edita directamente y se vuelve a la lista', () => {
        render(<FormulaField availableMetrics={['roic']} customMetrics={[]} initial='roic - roa' name='ranking' required title='Ordenar por' />);
        expect(screen.getByDisplayValue('roic - roa')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Volver a la lista de métricas' }));
        expect(screen.getByRole('combobox')).toBeInTheDocument();
    });

    it('RankingFields acepta el orden inicial ascendente', () => {
        render(<RankingFields availableMetrics={['roic']} customMetrics={[]} initialDirection='asc' />);
        expect(screen.getByRole('radio', { name: 'Menor primero' })).toBeChecked();
    });

    it('DirectionToggle comunica el cambio de orden', () => {
        const onChange = vi.fn();
        render(<DirectionToggle name='direction' onChange={onChange} value='desc' />);
        fireEvent.click(screen.getByRole('radio', { name: 'Menor primero' }));
        expect(onChange).toHaveBeenCalledWith('asc');
    });

    it('métrica personalizada: la vista previa sigue al identificador y la fórmula', () => {
        render(<CustomMetricFields />);
        expect(screen.getByText('Vista previa: identificador = fórmula')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText(/Identificador/), { target: { value: 'roic_spread' } });
        fireEvent.change(screen.getByLabelText(/Cálculo/), { target: { value: 'roic - roa' } });
        expect(screen.getByText('Vista previa: roic_spread = roic - roa')).toBeInTheDocument();
    });

    it('métrica personalizada: el guardado conserva el payload y resetea los campos y su vista previa', async () => {
        const save = vi.fn(async (_payload: FormData) => ({ ok: true }));
        render(
            <MutationForm action={save} resetOnSuccess showSuccessInline successMessage="Guardada">
                <CustomMetricFields />
                <button type="submit">Guardar métrica</button>
            </MutationForm>,
        );
        const name = screen.getByLabelText(/Nombre visible/);
        const key = screen.getByLabelText(/Identificador/);
        const formula = screen.getByLabelText(/Cálculo/);
        fireEvent.change(name, { target: { value: 'Diferencial de ROIC' } });
        fireEvent.change(key, { target: { value: 'roic_spread' } });
        fireEvent.change(formula, { target: { value: 'roic - roa' } });
        expect(screen.getByText('Vista previa: roic_spread = roic - roa')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar métrica' }));
        expect(await screen.findByText('Guardada')).toBeInTheDocument();
        expect(save).toHaveBeenCalledTimes(1);
        expect(Object.fromEntries(save.mock.calls[0][0])).toEqual({
            name: 'Diferencial de ROIC', metric_key: 'roic_spread', formula: 'roic - roa', unit: 'decimal', description: '',
        });
        expect(name).toHaveValue('');
        expect(key).toHaveValue('');
        expect(formula).toHaveValue('');
        expect(screen.getByText('Vista previa: identificador = fórmula')).toBeInTheDocument();
        expect(screen.queryByText('Vista previa: roic_spread = roic - roa')).not.toBeInTheDocument();
        fireEvent.change(formula, { target: { value: 'roic + roa' } });
        expect(screen.getByText('Vista previa: identificador = roic + roa')).toBeInTheDocument();
    });
});
