import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    push: vi.fn(), prefetch: vi.fn(), search: vi.fn(), popular: vi.fn(), loadPopular: vi.fn(),
    close: vi.fn(), scrollHash: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: m.push, prefetch: m.prefetch }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => m.search(q),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: (...a: unknown[]) => m.popular(...a),
}));
vi.mock('@/lib/popular-stocks-loader', () => ({ loadPopularStocks: (...a: unknown[]) => m.loadPopular(...a) }));
vi.mock('@/lib/search/search-command-store', () => ({ closeSearchCommand: () => m.close() }));
vi.mock('@/lib/search/scroll-to-hash', async (orig) => ({
    ...(await orig<typeof import('@/lib/search/scroll-to-hash')>()),
    scrollToHashAnchor: (h: string) => m.scrollHash(h),
}));
import { LocaleProvider } from '@/lib/i18n/client';
import SearchCommandDialog from '@/components/SearchCommandDialog';
import { fetchPopularStocks } from '@/lib/search/popular-stocks-fetch';

const stock = (symbol: string, extra: Record<string, unknown> = {}) => ({
    symbol, name: `${symbol} Corp`, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false, ...extra,
}) as unknown as StockWithWatchlistStatus;

function mount(props: { open?: boolean; initialStocks?: StockWithWatchlistStatus[]; focus?: () => HTMLElement | null } = {}) {
    const ui = (open: boolean) => (
        <LocaleProvider locale="es">
            <SearchCommandDialog open={open} initialStocks={props.initialStocks ?? []} getFocusTarget={props.focus ?? (() => null)} />
        </LocaleProvider>
    );
    const view = render(ui(props.open ?? true));
    return { ...view, setOpen: (o: boolean) => view.rerender(ui(o)) };
}
const input = () => screen.getByRole('combobox');
const type = (value: string) => fireEvent.change(input(), { target: { value } });

beforeEach(() => {
    Object.values(m).forEach((fn) => fn.mockReset());
    m.search.mockResolvedValue({ status: 'ok', stocks: [] });
    m.loadPopular.mockResolvedValue([]);
});

describe('buscador: populares', () => {
    it('con populares por props no las vuelve a pedir y las muestra con su encabezado', () => {
        mount({ initialStocks: [stock('AAPL'), stock('MSFT')] });
        expect(m.loadPopular).not.toHaveBeenCalled();
        expect(screen.getByText('AAPL Corp')).toBeInTheDocument();
        expect(screen.getByRole('combobox', { name: 'Buscar acciones o secciones' })).toBeVisible();
        expect(screen.getByRole('listbox', { name: 'Buscar acciones' })).toBeVisible();
        const apple = screen.getByRole('option', { name: /AAPL NASDAQ AAPL Corp/ });
        expect(within(apple).getByText('AAPL')).toBeVisible();
        expect(within(apple).getByText('NASDAQ')).toBeVisible();
    });

    it('en la lista vacía solo se enseñan 10 populares', () => {
        mount({ initialStocks: Array.from({ length: 14 }, (_, i) => stock(`T${i}`)) });
        expect(screen.getAllByRole('option').filter((o) => /Corp/.test(o.textContent ?? ''))).toHaveLength(10);
    });

    it('sin populares las carga perezosamente al abrir y las muestra', async () => {
        m.loadPopular.mockResolvedValue([stock('NVDA')]);
        mount();
        await screen.findByText('NVDA Corp');
        expect(m.loadPopular).toHaveBeenCalledTimes(1);
        expect(m.loadPopular.mock.calls[0][0]).toBe(fetchPopularStocks);
    });

    it('si el diálogo está cerrado no carga nada', () => {
        mount({ open: false });
        expect(m.loadPopular).not.toHaveBeenCalled();
    });

    it('mantiene la navegación visible y operativa mientras cargan las populares', async () => {
        m.loadPopular.mockReturnValue(new Promise(() => {}));
        mount();
        await screen.findByRole('status');
        const route = screen.getAllByRole('option')[0];
        fireEvent.click(route);
        expect(m.push).toHaveBeenCalledTimes(1);
    });

    it('un fallo tardío de populares no reemplaza el resultado de la búsqueda', async () => {
        let rejectPopular!: (error: Error) => void;
        m.loadPopular.mockReturnValue(new Promise((_, reject) => { rejectPopular = reject; }));
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('KO')] });
        mount();
        type('ko');
        await screen.findByText('KO Corp');
        await act(async () => { rejectPopular(new Error('red')); });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByText('KO Corp')).toBeInTheDocument();
        expect(m.search).toHaveBeenCalledTimes(1);
        type('');
        expect(screen.getByRole('alert')).toBeInTheDocument();
    });

    it('un fallo de carga enseña el error inline (no «sin acciones»)', async () => {
        m.loadPopular.mockRejectedValue(new Error('red'));
        mount();
        expect(await screen.findByRole('alert')).toHaveTextContent(/.+/);
        expect(screen.queryByText(/NVDA/)).toBeNull();
        expect(screen.getByRole('alert').parentElement?.querySelectorAll('.search-list-indicator')).toHaveLength(1);
    });

    it('un redirect de Next al cargar no se muestra como error', async () => {
        m.loadPopular.mockRejectedValue(Object.assign(new Error('r'), { digest: 'NEXT_REDIRECT;replace;/x' }));
        mount();
        await waitFor(() => expect(m.loadPopular).toHaveBeenCalled());
        await act(async () => { await Promise.resolve(); });
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('sin populares ni búsqueda dice que no hay acciones', async () => {
        mount();
        await waitFor(() => expect(screen.getByText(/\S/, { selector: '.search-list-indicator' })).toBeInTheDocument());
    });
});

describe('buscador: búsqueda con debounce', () => {
    it('busca con el texto recortado tras el debounce y pinta resultados con su cuenta', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('TSLA', { fichaCoverage: 'unknown' }), stock('TSM')] });
        mount({ initialStocks: [stock('AAPL')] });
        type('  tes  ');
        expect(m.search).not.toHaveBeenCalled();
        await screen.findByText('TSLA Corp');
        expect(m.search).toHaveBeenCalledTimes(1);
        expect(m.search).toHaveBeenCalledWith('tes');
        expect(screen.getByText('TSM Corp')).toBeInTheDocument();
        // La cuenta es de empresas (2): el pseudo-símbolo directo «TES» no
        // suma como empresa (auditoría 0d1ed8cf: «Microsoft» contaba 2).
        expect(screen.getByText(/Empresas \(2\)/, { selector: '[cmdk-group-heading]' })).toBeInTheDocument();
        // Cobertura sin verificar solo en el resultado que la declara.
        const hint = 'Cobertura de ficha no comprobada';
        expect(within(screen.getByRole('option', { name: /^TSLA / })).getByText(hint)).toBeVisible();
        expect(within(screen.getByRole('option', { name: /^TSM / })).queryByText(hint)).toBeNull();
        expect(screen.queryByText('AAPL Corp')).toBeNull();
    });

    it('teclear rápido solo dispara la última búsqueda', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('ABC')] });
        mount({ initialStocks: [stock('AAPL')] });
        type('a'); type('ab'); type('abc');
        await screen.findByText('ABC Corp');
        expect(m.search).toHaveBeenCalledTimes(1);
        expect(m.search).toHaveBeenCalledWith('abc');
    });

    it('sin empresas para un texto que no parece ticker ofrece la biblioteca, sin falso «sin resultados»', async () => {
        // A18: la paleta enlaza con /search; ya no hay callejón sin salida.
        mount({ initialStocks: [stock('AAPL')] });
        type('zzz zzz');
        await waitFor(() => expect(m.search).toHaveBeenCalled());
        await waitFor(() => expect(screen.queryByText('AAPL Corp')).toBeNull());
        expect(await screen.findByRole('option', { name: /Buscar en la biblioteca: «zzz zzz»/ })).toBeInTheDocument();
        expect(screen.queryByText('Sin resultados')).toBeNull();
    });

    it('estado error del proveedor: alerta inline y se conservan los resultados anteriores al reintentar', async () => {
        m.search.mockResolvedValueOnce({ status: 'ok', stocks: [stock('ONE')] });
        mount({ initialStocks: [stock('AAPL')] });
        type('one');
        await screen.findByText('ONE Corp');
        m.search.mockResolvedValueOnce({ status: 'error', stocks: [] });
        type('one2');
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        m.search.mockResolvedValueOnce({ status: 'ok', stocks: [stock('TWO')] });
        type('two');
        await screen.findByText('TWO Corp');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it.each(['debounce', 'error'])('Enter nunca abre el ticker anterior durante %s', async (phase) => {
        m.search.mockResolvedValueOnce({ status: 'ok', stocks: [stock('AAPL')] });
        mount({ initialStocks: [stock('NVDA')] });
        type('AAPL');
        await screen.findByText('AAPL Corp');
        m.search.mockResolvedValueOnce({ status: 'error', stocks: [] });
        type('MSFT');
        if (phase === 'error') await screen.findByRole('alert');
        fireEvent.keyDown(input(), { key: 'Enter' });
        expect(m.push).toHaveBeenCalledExactlyOnceWith('/research/MSFT');
        expect(screen.queryByText('AAPL Corp')).toBeNull();
    });

    it('un fallo de búsqueda ofrece una sola acción directa y ningún falso vacío', async () => {
        m.search.mockResolvedValue({ status: 'error', stocks: [] });
        mount();
        type('ZZZZ');
        await screen.findByRole('alert');
        const options = screen.getAllByRole('option', { name: /Abrir la ficha de «ZZZZ»/ });
        expect(options).toHaveLength(1);
        fireEvent.click(options[0]);
        expect(m.push).toHaveBeenCalledExactlyOnceWith('/research/ZZZZ');
        type('zzzz zzzz');
        const alert = await screen.findByRole('alert');
        expect(alert.parentElement?.querySelectorAll('.search-list-indicator')).toHaveLength(1);
        expect(screen.queryByText(/Sin resultados/)).toBeNull();
    });

    it('una excepción real de la búsqueda enseña el error', async () => {
        m.search.mockRejectedValue(new Error('timeout'));
        mount({ initialStocks: [stock('AAPL')] });
        type('xx');
        expect(await screen.findByRole('alert')).toBeInTheDocument();
    });

    it('un AbortError no enseña error', async () => {
        m.search.mockRejectedValue(Object.assign(new Error('abort'), { name: 'AbortError' }));
        mount({ initialStocks: [stock('AAPL')] });
        type('xx');
        await waitFor(() => expect(m.search).toHaveBeenCalled());
        await act(async () => { await Promise.resolve(); });
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('vaciar el texto vuelve a las populares y no busca', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('ONE')] });
        mount({ initialStocks: [stock('AAPL')] });
        type('one');
        await screen.findByText('ONE Corp');
        type('');
        expect(screen.getByText('AAPL Corp')).toBeInTheDocument();
        expect(screen.queryByText('ONE Corp')).toBeNull();
        expect(m.search).toHaveBeenCalledTimes(1);
    });

    it('limpiar con un toque vacía la consulta, vuelve a populares y devuelve el foco al campo', async () => {
        mount({ initialStocks: [stock('AAPL')] });
        type('MSFT');
        const clear = screen.getByRole('button', { name: 'Limpiar búsqueda' });
        expect(clear.className).toContain('size-11');
        fireEvent.click(clear);
        expect(input()).toHaveValue('');
        expect(input()).toHaveFocus();
        expect(screen.queryByRole('button', { name: 'Limpiar búsqueda' })).not.toBeInTheDocument();
        expect(screen.getByText('AAPL Corp')).toBeInTheDocument();
    });
    it('estrella y comparador son objetivos táctiles de 44px', () => {
        mount({ initialStocks: [stock('AAPL')] });
        expect(screen.getByRole('button', { name: /favorito/i }).className).toContain('h-11 w-11');
        expect(screen.getByRole('button', { name: /comparador/i }).className).toContain('h-11 w-11');
    });
    it('cerrar el diálogo resetea el texto y vuelve a las populares', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('ONE')] });
        const view = mount({ initialStocks: [stock('AAPL')] });
        type('one');
        await screen.findByText('ONE Corp');
        view.setOpen(false);
        view.setOpen(true);
        expect(input()).toHaveValue('');
        expect(screen.getByText('AAPL Corp')).toBeInTheDocument();
    });

    it('un comando exacto («NVDA FA») no pisa la selección con el primer stock', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('NVDA')] });
        mount({ initialStocks: [stock('AAPL')] });
        type('NVDA FA');
        await waitFor(() => expect(m.search).toHaveBeenCalled());
        const cmd = await screen.findByRole('option', { name: /NVDA FA/ });
        expect(cmd).toHaveAttribute('aria-selected', 'true');
    });

    it('empresas en un solo grupo: acciones y comandos parciales comparten encabezado', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('MSFT')] });
        mount({ initialStocks: [] });
        type('MSFT T');
        // 1 empresa + comando parcial en el mismo grupo; la cuenta solo
        // suma empresas, no comandos (auditoría 0d1ed8cf).
        const heading = await screen.findByText(/Empresas \(1\)/, { selector: '[cmdk-group-heading]' });
        const group = heading.closest('[cmdk-group]') as HTMLElement;
        expect(within(group).getByText('MSFT Corp')).toBeInTheDocument();
        expect(within(group).getByRole('option', { name: /MSFT TESIS/ })).toBeInTheDocument();
    });

    it('un ticker escrito que la búsqueda no devuelve ofrece abrir su ficha directamente', async () => {
        mount({ initialStocks: [stock('AAPL')] });
        type('kofi');
        const direct = await screen.findByRole('option', { name: /KOFI/ });
        fireEvent.mouseEnter(direct);
        expect(m.prefetch).toHaveBeenCalledWith('/research/KOFI');
        fireEvent.click(direct);
        expect(m.push).toHaveBeenCalledWith('/research/KOFI');
    });

    it('si el ticker escrito ya viene en los resultados no ofrece la opción directa', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('KO')] });
        mount({ initialStocks: [] });
        type('ko');
        await screen.findByText('KO Corp');
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
    });
});

describe('buscador: navegación', () => {
    it('elegir un stock cierra el buscador, vacía el texto y navega a su ficha en mayúsculas', () => {
        mount({ initialStocks: [stock('aapl')] });
        fireEvent.click(screen.getByRole('option', { name: /aapl Corp/ }));
        expect(m.close).toHaveBeenCalled();
        expect(m.push).toHaveBeenCalledWith('/research/AAPL');
        expect(m.scrollHash).not.toHaveBeenCalled();
    });

    it('pasar el ratón por un stock precarga su ficha', () => {
        mount({ initialStocks: [stock('AAPL')] });
        fireEvent.mouseEnter(screen.getByRole('option', { name: /AAPL Corp/ }));
        expect(m.prefetch).toHaveBeenCalledWith('/research/AAPL');
    });

    it('un reintento deliberado tras un disparo que no navegó vuelve a navegar; el mismo gesto no duplica', async () => {
        mount({ initialStocks: [stock('AAPL')] });
        const row = screen.getByRole('option', { name: /AAPL Corp/ });
        fireEvent.mouseDown(row, { button: 0 });
        expect(m.push).toHaveBeenCalledTimes(1);
        expect(m.push).toHaveBeenCalledWith('/research/AAPL');
        // Click del mismo gesto: deduplicado por el guard.
        fireEvent.click(row);
        expect(m.push).toHaveBeenCalledTimes(1);
        // Pasado el hueco del gesto y sin haber navegado, un segundo intento sí dispara (A11 vivo).
        await new Promise((resolve) => setTimeout(resolve, 650));
        fireEvent.click(row);
        expect(m.push).toHaveBeenCalledTimes(2);
        expect(m.push.mock.calls[1][0]).toBe('/research/AAPL');
    });

    it('un comando con ancla navega y hace su propio scroll al ancla', async () => {
        mount({ initialStocks: [stock('AAPL')] });
        type('MSFT GP');
        const cmd = await screen.findByRole('option', { name: /MSFT GP/ });
        fireEvent.mouseEnter(cmd);
        expect(m.prefetch).toHaveBeenCalledTimes(1);
        expect(m.prefetch.mock.calls[0][0]).not.toContain('#');
        fireEvent.click(cmd);
        expect(m.push).toHaveBeenCalledTimes(1);
        expect(m.push.mock.calls[0][0]).toContain('/research/MSFT');
        expect(m.scrollHash).toHaveBeenCalledTimes(1);
    });

    it('un prefijo parcial («MSFT T») sugiere comandos que navegan y precargan', async () => {
        mount({ initialStocks: [stock('AAPL')] });
        type('MSFT T');
        const option = await screen.findByRole('option', { name: /MSFT TESIS/ });
        fireEvent.mouseEnter(option);
        expect(m.prefetch).toHaveBeenCalled();
        fireEvent.click(option);
        expect(m.push).toHaveBeenCalledWith(expect.stringContaining('/research/MSFT'));
    });

    it('al cerrar con Escape pide cerrar el buscador y al terminar devuelve el foco al gatillo', async () => {
        const target = document.createElement('button');
        document.body.appendChild(target);
        const focus = vi.spyOn(target, 'focus');
        const view = mount({ initialStocks: [stock('AAPL')], focus: () => target });
        fireEvent.keyDown(input(), { key: 'Escape' });
        await waitFor(() => expect(m.close).toHaveBeenCalled());
        view.setOpen(false);
        await waitFor(() => expect(focus).toHaveBeenCalled());
        target.remove();
    });
});
