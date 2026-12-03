import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ThesisInvalidationRule } from '@/lib/research/thesis-invalidation-rules';
const mocks = vi.hoisted(() => ({ save: vi.fn() }));
vi.mock('@/lib/actions/research.actions', () => ({ saveThesisInvalidationRules: mocks.save }));
import ThesisInvalidationRulesForm from '@/components/research/ThesisInvalidationRulesForm';
const rule: ThesisInvalidationRule = { metric: 'precio', operator: '<', threshold: 100, description: 'Límite local' };
const open = () => fireEvent.click(screen.getByText('Añadir criterio medible'));
const submit = () => fireEvent.submit(screen.getByRole('button', { name: 'Guardar criterio' }).closest('form')!);
beforeEach(() => vi.clearAllMocks());

describe('Thesis invalidation criteria touch targets', () => {
describe('nombre accesible del formulario de criterios', () => {
    // Convive en la ficha con el form de supuesto humano y el de ficha
    // verificada: sin nombre no se expone como landmark «form» (#6627).
    it('se anuncia como «Añadir criterio de invalidación»', () => {
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[rule]} />);
        open();
        expect(screen.getByRole('form', { name: 'Añadir criterio de invalidación' })).toBeInTheDocument();
    });
});

    it('el botón Quitar tiene altura táctil en móvil (medido 16px a 375px en prod, 3-dic-2026)', () => {
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[rule]} />);
        const removeButton = screen.getByRole('button', { name: /Quitar/ });
        expect(removeButton).toHaveClass('min-h-[44px]');
        expect(removeButton).toHaveClass('min-w-[44px]');
        expect(removeButton).toHaveClass('sm:min-h-0');
    });
});

describe('Thesis invalidation criteria local interaction', () => {
    it('explains the empty state and validates threshold before calling the action', () => {
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        expect(screen.getByText(/Ninguno todavía/)).toBeVisible();
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: 'NaN' } }); submit();
        expect(screen.getByRole('alert')).toHaveTextContent('El umbral debe ser un número');
        expect(mocks.save).not.toHaveBeenCalled();
    });
    it('persists a comma-decimal rule preserving prior rules and trims its description', async () => {
        mocks.save.mockResolvedValue({ ok: true, count: 2 });
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[rule]} />); open();
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '−10,5' } });
        fireEvent.change(screen.getByLabelText('Operador'), { target: { value: '<=' } });
        fireEvent.change(screen.getByLabelText('Descripción (opcional)'), { target: { value: '  Revisar  ' } }); submit();
        expect(await screen.findByRole('status')).toHaveTextContent('Se vigilan 2 criterios');
        expect(mocks.save).toHaveBeenCalledWith('TEST', [rule, { metric: 'margen_seguridad_pct', operator: '<=', threshold: -10.5, description: 'Revisar' }]);
        expect(screen.getByLabelText('Umbral')).toHaveValue('');
        expect(screen.getByLabelText('Descripción (opcional)')).toHaveValue('');
        expect(screen.getByText('Límite local', { exact: false })).toBeVisible();
    });
    it('requires a custom metric name then saves the named criterion with no optional description', async () => {
        mocks.save.mockResolvedValue({ ok: true, count: 1 });
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        fireEvent.change(screen.getByLabelText('Métrica'), { target: { value: 'metrica:' } });
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '0.08' } }); submit();
        expect(screen.getByRole('alert')).toHaveTextContent('Escribe el nombre');
        expect(mocks.save).not.toHaveBeenCalled();
        fireEvent.change(screen.getByLabelText('Nombre'), { target: { value: ' roic ' } }); submit();
        expect(await screen.findByRole('status')).toHaveTextContent('Se vigila 1 criterio');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(mocks.save).toHaveBeenCalledWith('TEST', [{ metric: 'metrica:roic', operator: '<', threshold: 0.08, description: null }]);
    });
    it('does not remove existing rules on an action error and recovers when retried', async () => {
        mocks.save.mockResolvedValueOnce({ ok: false, error: 'No disponible' }).mockResolvedValueOnce({ ok: true, count: 0 });
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[rule]} />);
        fireEvent.click(screen.getByRole('button', { name: /Quitar criterio/ }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No disponible');
        expect(screen.getByRole('button', { name: /Quitar criterio/ })).toBeEnabled();
        fireEvent.click(screen.getByRole('button', { name: /Quitar criterio/ }));
        expect(await screen.findByRole('status')).toHaveTextContent('Sin criterios medibles: no se vigila nada.');
        expect(screen.queryByRole('button', { name: /Quitar criterio/ })).not.toBeInTheDocument();
        expect(mocks.save).toHaveBeenLastCalledWith('TEST', []);
    });
    it('blocks duplicate submits and removal while save is pending', async () => {
        let finish!: (result: { ok: true; count: number }) => void;
        mocks.save.mockReturnValue(new Promise(resolve => { finish = resolve; }));
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[{ ...rule, description: null }]} />); open();
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '2' } }); submit();
        expect(screen.getByRole('button', { name: 'Guardando…' })).toBeDisabled();
        expect(screen.getByRole('button', { name: /Quitar criterio/ })).toBeDisabled();
        fireEvent.submit(screen.getByRole('button', { name: 'Guardando…' }).closest('form')!);
        expect(mocks.save).toHaveBeenCalledOnce();
        await act(async () => finish({ ok: true, count: 2 }));
        expect(screen.getByRole('button', { name: 'Guardar criterio' })).toBeEnabled();
    });
    it('un umbral inválido se enlaza al campo, lo marca y le da el foco; corregirlo quita el enlace', async () => {
        mocks.save.mockResolvedValue({ ok: true, count: 1 });
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        const threshold = screen.getByLabelText('Umbral');
        fireEvent.change(threshold, { target: { value: 'abc' } }); submit();
        const alert = screen.getByRole('alert');
        expect(threshold).toHaveAttribute('aria-invalid', 'true');
        expect(threshold.getAttribute('aria-describedby')).toBe(alert.id);
        expect(threshold).toHaveFocus();
        fireEvent.change(threshold, { target: { value: '5' } }); submit();
        expect(await screen.findByRole('status')).toHaveTextContent('Se vigila 1 criterio');
        expect(threshold).not.toHaveAttribute('aria-invalid');
        expect(threshold).not.toHaveAttribute('aria-describedby');
    });
    it('un nombre de métrica vacío apunta al campo Nombre, no al umbral', () => {
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        fireEvent.change(screen.getByLabelText('Métrica'), { target: { value: 'metrica:' } });
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '1' } }); submit();
        const name = screen.getByLabelText('Nombre');
        expect(name).toHaveAttribute('aria-invalid', 'true');
        expect(name.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
        expect(name).toHaveFocus();
        expect(screen.getByLabelText('Umbral')).not.toHaveAttribute('aria-invalid');
    });
    it('si la acción lanza, no se queda bloqueado: alerta, botón libre y el umbral escrito se conserva', async () => {
        mocks.save.mockRejectedValueOnce(new Error('red'));
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '7' } });
        await act(async () => { submit(); });
        expect(screen.getByRole('alert')).toHaveTextContent('No se pudo guardar el criterio');
        expect(screen.getByRole('button', { name: 'Guardar criterio' })).toBeEnabled();
        expect(screen.getByLabelText('Umbral')).toHaveValue('7');
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
    it('un fallo devuelto por la acción también conserva el umbral escrito', async () => {
        mocks.save.mockResolvedValueOnce({ ok: false, error: 'No disponible' });
        render(<ThesisInvalidationRulesForm ticker="TEST" initialRules={[]} />); open();
        fireEvent.change(screen.getByLabelText('Umbral'), { target: { value: '7' } });
        await act(async () => { submit(); });
        expect(screen.getByRole('alert')).toHaveTextContent('No disponible');
        expect(screen.getByLabelText('Umbral')).toHaveValue('7');
    });
});
