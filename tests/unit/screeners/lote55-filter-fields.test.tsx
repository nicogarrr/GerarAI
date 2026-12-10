import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';

import { CriterionFields, FormulaField } from '@/components/screeners/FilterFields';

beforeAll(() => {
    Element.prototype.scrollIntoView = () => {};
});
afterEach(cleanup);

describe('FilterFields (lote 55): huecos del refuerzo', () => {
    it('«Fórmula…» abre el modo libre: escribe la expresion en el campo y «Volver» restaura la lista limpia', async () => {
        render(<FormulaField name="ranking" title="Ordenar por" availableMetrics={['roic']} customMetrics={[]} />);
        fireEvent.click(screen.getByRole('combobox'));
        fireEvent.click(await screen.findByText('Fórmula…'));
        const input = screen.getByPlaceholderText('roic - roa');
        fireEvent.change(input, { target: { value: 'roic - roa' } });
        expect((document.querySelector('input[name="ranking"]') as HTMLInputElement).value).toBe('roic - roa');
        fireEvent.click(screen.getByRole('button', { name: 'Volver a la lista de métricas' }));
        expect(screen.getByRole('combobox')).toBeTruthy();
        expect((document.querySelector('input[name="ranking"]') as HTMLInputElement).value).toBe('');
    });

    it('«Quitar selección» deja el campo vacio', async () => {
        render(<FormulaField name="ranking" title="Ordenar por" initial="roic" availableMetrics={['roic']} customMetrics={[]} />);
        expect((document.querySelector('input[name="ranking"]') as HTMLInputElement).value).toBe('roic');
        fireEvent.click(screen.getByRole('combobox'));
        fireEvent.click(await screen.findByText('Quitar selección'));
        expect((document.querySelector('input[name="ranking"]') as HTMLInputElement).value).toBe('');
    });

    it('el operador se cambia por radio y queda marcado', () => {
        render(<CriterionFields availableMetrics={['roic']} customMetrics={[]} number={1} />);
        const lt = screen.getByRole('radio', { name: 'Menor que' });
        expect(lt).not.toBeChecked();
        fireEvent.click(lt);
        expect(screen.getByRole('radio', { name: 'Menor que' })).toBeChecked();
        expect(screen.getByRole('radio', { name: 'Mayor o igual que' })).not.toBeChecked();
    });

    it('«Otra métrica» como lado derecho cambia el input de valor por un segundo selector', () => {
        render(<CriterionFields availableMetrics={['roic', 'roa']} customMetrics={[]} number={1} />);
        expect(screen.getByRole('radio', { name: 'Valor' })).toBeChecked();
        fireEvent.click(screen.getByRole('radio', { name: 'Métrica' }));
        expect(screen.getByRole('radio', { name: 'Métrica' })).toBeChecked();
        // Ahora hay DOS selectores de metrica (izquierdo y derecho)
        expect(screen.getAllByRole('combobox')).toHaveLength(2);
    });
});
