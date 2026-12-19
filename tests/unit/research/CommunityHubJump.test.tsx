import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CommunityHubJump } from '@/components/research/CommunityHubJump';
import researchEs from '@/lib/i18n/messages/es/research.json';

const mocks = vi.hoisted(() => ({ push: vi.fn(), searchStocksWithStatus: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: mocks.push }) }));
vi.mock('@/lib/actions/finnhub.actions', () => mocks);

const stock = (symbol: string, name: string) => ({
  symbol, name, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false,
});
const nvidia = { status: 'ok', stocks: [stock('NVDA', 'NVIDIA Corp')] };
const input = () => screen.getByRole('combobox', { name: researchEs.forum.hubJumpLabel });
function write(value: string) {
  act(() => input().focus());
  fireEvent.change(input(), { target: { value } });
}
function clickOpen() {
  const button = screen.getByRole('button', { name: 'Abrir foro' });
  // El navegador desenfoca el campo ANTES de disparar submit.
  act(() => button.focus());
  fireEvent.click(button);
}
async function settle(ms = 300) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  await act(async () => {
    await vi.dynamicImportSettled();
    await vi.advanceTimersByTimeAsync(0);
  });
}

describe('Comunidad · acceso por nombre o símbolo', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    mocks.searchStocksWithStatus.mockResolvedValue(nvidia);
    render(<CommunityHubJump />);
    // jsdom no calcula geometría: un ancla con bottom=0 se interpreta
    // como un buscador que se ha desplazado por encima del viewport.
    vi.spyOn(input().parentElement!, 'getBoundingClientRect').mockReturnValue(new DOMRect(16, 200, 320, 44));
  });
  afterEach(() => { vi.useRealTimers(); });

  it.each(['botón', 'Intro', 'sugerencia'])('NVIDIA abre NVDA con %s, no un foro para el texto escrito', async (method) => {
    write('nvidia');
    await settle();
    const option = screen.getByRole('option', { name: /NVDA/ });
    if (method === 'botón') clickOpen();
    else if (method === 'Intro') fireEvent.keyDown(input(), { key: 'Enter' });
    else fireEvent.click(option);
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/NVDA/foro');
    expect(mocks.searchStocksWithStatus).toHaveBeenCalledTimes(1);
  });

  it('el botón confirma la opción activa aunque ya haya perdido el foco', async () => {
    mocks.searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'AMD')] });
    write('am');
    await settle();
    fireEvent.keyDown(input(), { key: 'ArrowDown' });
    fireEvent.keyDown(input(), { key: 'ArrowDown' });
    clickOpen();
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/AMD/foro');
  });

  it('Intro durante el debounce espera el resultado sin repetir la búsqueda', async () => {
    write('nvidia');
    fireEvent.keyDown(input(), { key: 'Enter' });
    expect(mocks.push).not.toHaveBeenCalled();
    await settle(600);
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/NVDA/foro');
    expect(mocks.searchStocksWithStatus).toHaveBeenCalledTimes(1);
  });

  it('clic durante la consulta reutiliza esa petición y no abre el texto como símbolo', async () => {
    const pending = Promise.withResolvers<typeof nvidia>();
    mocks.searchStocksWithStatus.mockReturnValue(pending.promise);
    write('nvidia');
    await settle();
    clickOpen();
    expect(mocks.push).not.toHaveBeenCalled();
    await act(async () => { pending.resolve(nvidia); });
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/NVDA/foro');
    expect(mocks.searchStocksWithStatus).toHaveBeenCalledTimes(1);
  });

  it('editar mientras se espera cancela la navegación anterior', async () => {
    const pending = Promise.withResolvers<typeof nvidia>();
    mocks.searchStocksWithStatus.mockReturnValueOnce(pending.promise);
    mocks.searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('MSFT', 'Microsoft')] });
    write('nvidia');
    fireEvent.keyDown(input(), { key: 'Enter' });
    fireEvent.change(input(), { target: { value: 'Microsoft' } });
    await act(async () => { pending.resolve(nvidia); });
    expect(mocks.push).not.toHaveBeenCalled();
    await settle();
    clickOpen();
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/MSFT/foro');
  });

  it('si falla el proveedor, avisa sin navegar y permite reintentar', async () => {
    mocks.searchStocksWithStatus.mockResolvedValueOnce({ status: 'error', stocks: [] });
    write('nvidia');
    clickOpen();
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent(/fallo del proveedor/);
    expect(mocks.push).not.toHaveBeenCalled();
    clickOpen();
    await settle();
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/NVDA/foro');
  });

  it('sin sugerencias admite un símbolo manual válido, no una frase', async () => {
    mocks.searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
    write('empresa sin ticker');
    await settle();
    clickOpen();
    expect(input()).toHaveAttribute('aria-invalid', 'true');
    expect(input()).toHaveFocus();
    expect(mocks.push).not.toHaveBeenCalled();
    write(' san.mc ');
    await settle();
    clickOpen();
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/SAN.MC/foro');
  });

  it.each(['botón', 'Intro'])('sin empresa, %s no es un callejón: guía a elegir y enfoca el buscador', async (method) => {
    const button = screen.getByRole('button', { name: 'Abrir foro' });
    // Nunca deshabilitado: un botón muerto no explica qué falta.
    expect(button).toBeEnabled();
    expect(button).toHaveAttribute('aria-describedby', 'community-ticker-hint');
    expect(document.getElementById('community-ticker-hint')).toHaveTextContent(researchEs.forum.hubJumpHint);
    if (method === 'botón') clickOpen();
    else {
      act(() => input().focus());
      fireEvent.keyDown(input(), { key: 'Enter' });
    }
    expect(screen.getByRole('alert')).toHaveTextContent(researchEs.forum.hubJumpEmpty);
    expect(input()).toHaveFocus();
    expect(input()).toHaveAttribute('aria-invalid', 'true');
    expect(input()).toHaveAttribute('aria-describedby', 'community-ticker-error');
    expect(mocks.push).not.toHaveBeenCalled();
    expect(mocks.searchStocksWithStatus).not.toHaveBeenCalled();
    // Al escribir, el aviso se retira y el flujo normal sigue vivo.
    write('nvidia');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await settle();
    clickOpen();
    expect(mocks.push).toHaveBeenCalledExactlyOnceWith('/research/NVDA/foro');
  });

  it('solo espacios cuenta como sin empresa, no como ticker inválido', () => {
    write('   ');
    clickOpen();
    expect(screen.getByRole('alert')).toHaveTextContent(researchEs.forum.hubJumpEmpty);
    expect(input()).toHaveFocus();
    expect(mocks.push).not.toHaveBeenCalled();
  });
});
