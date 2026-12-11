/**
 * Aviso suave de formato del NIF del declarante (modelo 720): aparece con
 * formato dudoso o control erróneo, NO con uno válido, y NUNCA bloquea el
 * guardado (puede ser un identificador fiscal extranjero).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import TaxDeclarantForm from '@/components/settings/TaxDeclarantForm';
import { saveTaxDeclarant } from '@/lib/actions/taxes.actions';

vi.mock('@/lib/actions/taxes.actions', () => ({
  saveTaxDeclarant: vi.fn(),
}));
vi.mock('@/lib/toast', () => ({
  showErrorToast: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

import { showErrorToast } from '@/lib/toast';
import { toast } from 'sonner';

const INITIAL = {
  apellidos_nombre: '',
  nif: '',
  numero_declaracion: '',
  telefono: '',
  filed_720_before: null,
  custody: {},
  custody_entities: {},
  first_acquisition_dates: {},
  partidas: [] as string[],
};

const SAVED = {
  ...INITIAL,
  apellidos_nombre: 'GARCIA, NICO',
  nif: 'DE123456789',
};

function nifInput() {
  return screen.getByLabelText('NIF');
}

describe('TaxDeclarantForm: aviso suave de NIF', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(saveTaxDeclarant).mockResolvedValue(SAVED as never);
  });

  it('sin aviso cuando el NIF está vacío', () => {
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('sin aviso con DNI válido', () => {
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.change(nifInput(), { target: { value: '12345678Z' } });
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('avisa con dígito de control erróneo pero el guardado NO se bloquea', async () => {
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.change(nifInput(), { target: { value: '12345678A' } });
    expect(screen.getByRole('status').textContent).toContain('dígito de control');
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(saveTaxDeclarant).toHaveBeenCalledTimes(1));
  });

  it('avisa con formato no español (extranjero) y el guardado NO se bloquea', async () => {
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.change(nifInput(), { target: { value: 'DE123456789' } });
    expect(screen.getByRole('status').textContent).toContain('extranjero');
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(saveTaxDeclarant).toHaveBeenCalledTimes(1));
  });
});

describe('TaxDeclarantForm: país de custodia desde el ISIN', () => {
  it('pre-rellena el país con las dos primeras letras del ISIN, respeta el guardado y deja las cuentas en blanco', () => {
    render(
      <TaxDeclarantForm
        initial={{
          ...INITIAL,
          custody: { CA0001171069: 'ES' },
          partidas: ['CA0001171069', 'US0001171092', 'cash:EUR'],
        } as never}
      />,
    );
    // Guardado manda: CA0001171069 tenía ES y no se sobreescribe con CA.
    expect(screen.getByLabelText('País de custodia de CA0001171069')).toHaveValue('ES');
    // Sin guardar: US0001171092 se deduce del ISIN (US).
    expect(screen.getByLabelText('País de custodia de US0001171092')).toHaveValue('US');
    // Las cuentas no tienen ISIN: sin país deducible.
    expect(screen.getByLabelText('País de custodia de Cuenta EUR')).toHaveValue('');
    expect(screen.getByText(/se rellena con las dos primeras letras del ISIN/)).toBeInTheDocument();
  });
});

describe('TaxDeclarantForm: fallo de guardado', () => {
  beforeEach(() => vi.clearAllMocks());

  it('fallo genérico: alerta persistente con foco, sin toast', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Fallo');
    expect(alert).toHaveAttribute('tabindex', '-1');
    expect(document.activeElement).toBe(alert);
    expect(showErrorToast).not.toHaveBeenCalled();
    // Un fallo nunca anuncia éxito (mutante: toast.success dentro del catch).
    // Cobertura trasladada del test retirado de SettingsForms.tax-currency.
    expect(toast.success).not.toHaveBeenCalled();
    // El finally devuelve busy=false: el formulario queda usable tras el fallo.
    expect(screen.getByRole('button', { name: 'Guardar' })).not.toBeDisabled();
  });

  it.each([['Failed to fetch'], ['Failed to find Server Action']])('fallo accionable (%s): alerta y un toast con Reintentar funcional', async (message) => {
    vi.mocked(saveTaxDeclarant).mockRejectedValueOnce(new Error(message)).mockResolvedValue(SAVED as never);
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
    const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => void;
    await retry();
    await waitFor(() => expect(saveTaxDeclarant).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('Reintentar guarda los valores actuales, no los del render que falló', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue(SAVED as never);
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
    // Edición posterior al fallo: limpia la alerta, pero el toast sigue vivo.
    fireEvent.change(nifInput(), { target: { value: '12345678Z' } });
    const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => void;
    await retry();
    await waitFor(() => expect(saveTaxDeclarant).toHaveBeenCalledTimes(2));
    expect(vi.mocked(saveTaxDeclarant).mock.calls[1][0]).toMatchObject({ nif: '12345678Z' });
  });

  it('Reintentar con un guardado en curso no duplica el envío', async () => {
    let resolveSecond!: (v: unknown) => void;
    vi.mocked(saveTaxDeclarant).mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValueOnce(new Promise((r) => { resolveSecond = r as (v: unknown) => void; }));
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(saveTaxDeclarant).toHaveBeenCalledTimes(2));
    const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => void;
    await retry();
    expect(saveTaxDeclarant).toHaveBeenCalledTimes(2);
    resolveSecond(SAVED);
  });

  it('excepción duplicada (causa informativa): alerta y un único toast', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Alert already exists'));
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
  });

  it('la alerta se limpia al editar un campo', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    fireEvent.change(nifInput(), { target: { value: '12345678Z' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('la alerta se limpia al cambiar «presentaste el 720»', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    render(<TaxDeclarantForm initial={INITIAL as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    fireEvent.change(screen.getByLabelText('Presentaste el 720 en ejercicios anteriores'), { target: { value: 'true' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('la alerta se limpia al editar la custodia de una partida', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    render(<TaxDeclarantForm initial={{ ...INITIAL, partidas: ['ES0000000000'] } as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    fireEvent.change(screen.getByLabelText('País de custodia de ES0000000000'), { target: { value: 'GB' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('la alerta se limpia al editar la fecha o la entidad de una partida', async () => {
    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    render(<TaxDeclarantForm initial={{ ...INITIAL, partidas: ['ES0000000000'] } as never} />);
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    fireEvent.change(screen.getByLabelText('Primera adquisición'), { target: { value: '2024-01-15' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    vi.mocked(saveTaxDeclarant).mockRejectedValue(new Error('Fallo'));
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await screen.findByRole('alert');
    fireEvent.change(screen.getByLabelText('Entidad depositaria'), { target: { value: 'Banco' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

// /settings monta 4 forms en una página (3-dic-2026, prod 375px): IBKR e IA
// ya tenían nombre accesible (settings.ibkr/llm.formAria); Avisos DCA y
// Datos fiscales no, y un lector de pantalla los anunciaba como «formulario»
// indistinguibles. WCAG: landmarks/formularios repetidos necesitan nombre.

describe('nombre accesible del formulario', () => {
    it('el form de datos fiscales se anuncia con su nombre', () => {
        render(<TaxDeclarantForm initial={INITIAL as never} />);
        expect(screen.getByRole('form', { name: 'Datos fiscales del declarante' })).toBeInTheDocument();
    });
});
