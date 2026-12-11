import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const { createAlert, showError, toastInfo, toastError, toastSuccess } = vi.hoisted(() => ({
  createAlert: vi.fn(),
  showError: vi.fn(),
  toastInfo: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}));
vi.mock('@/lib/actions/alerts.actions', () => ({ createAlertResult: createAlert }));
vi.mock('@/lib/toast', () => ({ showErrorToast: showError }));
vi.mock('sonner', () => ({ toast: { success: toastSuccess, info: toastInfo, error: toastError } }));
import QuickAlertPopoverBody from '@/components/research/QuickAlertPopoverBody';

function setup() {
  render(<QuickAlertPopoverBody ticker="AAPL" />);
}
function priceInput() {
  return screen.getByLabelText(/Precio objetivo/);
}
function submit(value?: string) {
  if (value !== undefined) fireEvent.change(priceInput(), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: '+ Alerta' }));
}

describe('QuickAlertPopoverBody errores visibles', () => {
  beforeEach(() => vi.clearAllMocks());

  it('conserva la unidad de cotización en el campo y la confirmación, sin cambiar el valor enviado', async () => {
    createAlert.mockResolvedValue({ ok: true });
    render(<QuickAlertPopoverBody ticker="VOD.L" currency="GBp" />);
    expect(priceInput()).toHaveAccessibleName('Precio objetivo en GBp');
    expect(priceInput()).toHaveAttribute('placeholder', 'Precio objetivo (GBp)');
    submit('123,45');
    await waitFor(() => expect(createAlert).toHaveBeenCalledWith(expect.objectContaining({ condition: { operator: '>', value: 123.45 } })));
    expect(await screen.findByRole('status')).toHaveTextContent(/123,45.*p/);
  });

  it('precio inválido: aviso persistente con foco, sin backend y sin toast', () => {
    setup();
    submit('abc');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Introduce un precio objetivo válido');
    expect(priceInput()).toHaveAttribute('aria-invalid', 'true');
    expect(priceInput()).toHaveAttribute('aria-describedby', expect.stringContaining(alert.id));
    expect(document.activeElement).toBe(priceInput());
    expect(createAlert).not.toHaveBeenCalled();
    expect(toastError).not.toHaveBeenCalled();
    expect(showError).not.toHaveBeenCalled();
  });

  it('rechazo de negocio: aviso persistente con su mensaje, sin toast', async () => {
    createAlert.mockResolvedValue({ ok: false, cause: 'validation', message: 'Símbolo no reconocido: AAPL. Comprueba que exista en bolsa.' });
    setup();
    submit('150');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Símbolo no reconocido: AAPL');
    expect(toastError).not.toHaveBeenCalled();
    expect(toastInfo).not.toHaveBeenCalled();
  });

  it('duplicada: aviso persistente y además un único toast informativo', async () => {
    createAlert.mockResolvedValue({ ok: false, cause: 'duplicate', message: 'Ya tienes esta alerta configurada.' });
    setup();
    submit('150');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Ya tienes esta alerta configurada.');
    await waitFor(() => expect(toastInfo).toHaveBeenCalledTimes(1));
  });

  it('fallo inesperado: aviso persistente amigable y sin toast', async () => {
    createAlert.mockRejectedValue(new Error('boom'));
    setup();
    submit('150');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('boom');
    expect(showError).not.toHaveBeenCalled();
    expect(toastError).not.toHaveBeenCalled();
  });

  it.each([['Failed to fetch'], ['Failed to find Server Action']])('fallo accionable (%s): aviso visible y además toast con acción', async (message) => {
    createAlert.mockRejectedValue(new Error(message));
    setup();
    submit('150');
    await screen.findByRole('alert');
    await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
  });

  it('excepción duplicada (causa informativa): aviso visible y un único toast', async () => {
    createAlert.mockRejectedValue(new Error('Alert already exists'));
    setup();
    submit('150');
    await screen.findByRole('alert');
    await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
  });

  it('cambiar de tipo limpia el aviso y deja el importe sin aria de error', async () => {
    createAlert.mockResolvedValue({ ok: false, cause: 'validation', message: 'Símbolo no reconocido: AAPL.' });
    setup();
    submit('150');
    await screen.findByRole('alert');
    fireEvent.keyDown(screen.getByRole('combobox', { name: 'Tipo de alerta' }), { key: 'ArrowDown' });
    fireEvent.click(await screen.findByRole('option', { name: 'Precio por debajo de' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(priceInput()).not.toHaveAttribute('aria-invalid', 'true');
    expect(priceInput()).toHaveAccessibleDescription(/sin divisa/);
  });

  it('error en tipo sin importe (noticia): el foco cae en la alerta, que es enfocable', async () => {
    createAlert.mockRejectedValue(new Error('boom'));
    setup();
    fireEvent.keyDown(screen.getByRole('combobox', { name: 'Tipo de alerta' }), { key: 'ArrowDown' });
    fireEvent.click(await screen.findByRole('option', { name: 'Nueva noticia' }));
    expect(screen.queryByLabelText(/Precio objetivo/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Se guarda solo el número/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '+ Alerta' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveAttribute('tabindex', '-1');
    expect(document.activeElement).toBe(alert);
  });

  it('el aviso se limpia al volver a escribir', async () => {
    createAlert.mockResolvedValue({ ok: false, cause: 'validation', message: 'Símbolo no reconocido: AAPL.' });
    setup();
    submit('150');
    await screen.findByRole('alert');
    fireEvent.change(priceInput(), { target: { value: '151' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(priceInput()).not.toHaveAttribute('aria-invalid', 'true');
  });

  it('Reintentar crea con los valores actuales, no los del render que falló', async () => {
    createAlert.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({ ok: true, alert: { id: 'a3' } });
    setup();
    submit('150');
    await screen.findByRole('alert');
    await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
    fireEvent.change(priceInput(), { target: { value: '151' } });
    const retry = showError.mock.calls[0][1].onRetry as () => void;
    await retry();
    await waitFor(() => expect(createAlert).toHaveBeenCalledTimes(2));
    expect(createAlert.mock.calls[1][0].condition.value).toBe(151);
  });

  it('Reintentar con una creación en curso no duplica el envío', async () => {
    let resolveSecond!: (v: unknown) => void;
    createAlert.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValueOnce(new Promise((r) => { resolveSecond = r; }));
    setup();
    submit('150');
    await screen.findByRole('alert');
    await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole('button', { name: '+ Alerta' }));
    await waitFor(() => expect(createAlert).toHaveBeenCalledTimes(2));
    const retry = showError.mock.calls[0][1].onRetry as () => void;
    await retry();
    expect(createAlert).toHaveBeenCalledTimes(2);
    resolveSecond({ ok: true, alert: { id: 'a4' } });
  });

  it('el aviso anterior se limpia al reenviar, antes de que responda el backend', async () => {
    createAlert.mockRejectedValueOnce(new Error('boom'));
    setup();
    submit('150');
    await screen.findByRole('alert');
    let resolveNext!: (v: unknown) => void;
    createAlert.mockReturnValueOnce(new Promise((r) => { resolveNext = r; }));
    fireEvent.click(screen.getByRole('button', { name: '+ Alerta' }));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    resolveNext({ ok: true, alert: { id: 'a2' } });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledTimes(1));
  });

  it('al crear con éxito no queda aviso y se celebra por toast', async () => {
    createAlert.mockResolvedValue({ ok: true, alert: { id: 'a1' } });
    setup();
    submit('150');
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(priceInput()).toHaveAccessibleDescription(/sin divisa/);
    expect((priceInput() as HTMLInputElement).value).toBe('');
  });
});
