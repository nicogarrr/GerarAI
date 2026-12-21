import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarDcaResult } from '@/lib/actions/propicks-radar-dca.actions';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock('@/lib/actions/propicks-radar-dca.actions', () => ({ getRadarDcaOpportunities: vi.fn() }));
import { getRadarDcaOpportunities } from '@/lib/actions/propicks-radar-dca.actions';
import RadarDcaView from '@/components/proPicks/RadarDcaView';

const mockGet = vi.mocked(getRadarDcaOpportunities);

const RESULT: RadarDcaResult = {
    as_of: '2026-10-31',
    page: 1,
    page_size: 20,
    total: 2,
    has_more: false,
    sectors: ['Technology'],
    counts_by_level: { '4': 1, '1': 1 },
    coverage: { universe: 27, evaluated: 26, ok: 25, invalid: 1, stale: 0 },
    items: [
        {
            ticker: 'T04', name: 'Co 4', sector: 'Technology', currency: 'USD',
            level: 4, level_label: '4X DCA', status: 'forming', signal_date: '2026-10-29',
            close: 91.5, price_date: '2026-10-29', source: 'yfinance', price_verified: true,
            confirmed_level: 1, confirmed_period: '2026-09', clear_price_signal: true,
            change: { status: 'compared', changed: true, from_level: 3, to_level: 4, since_price_date: '2026-10-15' },
            formula_version: 'nico-v1', scan_date: '2026-10-30',
            drawdown: 0.5, sma_gap: 0.25, quality: { passed: true, reasons: [], policy: 'quality-v1', market_cap_usd: 2_000_000_000 },
        },
        {
            ticker: 'T01', name: 'Co 1', sector: 'Technology', currency: 'USD',
            level: 1, level_label: '1X DCA', status: 'confirmed', signal_date: '2026-10-28',
            close: 50, price_date: '2026-10-28', source: 'yfinance', price_verified: false,
            confirmed_level: 1, confirmed_period: '2026-10', clear_price_signal: false,
            change: { status: 'history_pending', changed: null },
            formula_version: 'nico-v1', scan_date: '2026-10-30',
            drawdown: 0.5, sma_gap: 0.25, quality: { passed: false, reasons: ['quality_funnel_not_passed'], policy: 'quality-v1', market_cap_usd: null },
        },
    ],
};

describe('RadarDcaView', () => {
    beforeEach(() => {
        window.history.replaceState(null, '', '/propicks?tab=oportunidades');
        mockGet.mockReset();
        mockGet.mockResolvedValue(RESULT);
    });

    it('muestra nivel, estado, 4X claro y cobertura honesta', async () => {
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        expect(screen.getByText('4X claro')).toBeInTheDocument();
        expect(screen.getByText('En formación')).toBeInTheDocument();
        expect(screen.getByText('Confirmado')).toBeInTheDocument();
        expect(screen.getByText(/Cambio 3X → 4X/)).toBeInTheDocument();
        expect(screen.getByText('Precio sin verificación independiente')).toBeInTheDocument();
        expect(screen.getByText('Calidad clara')).toBeInTheDocument();
        expect(screen.getByText(/25 vigentes \+ 1 fuera = 26 evaluadas de 27/)).toBeInTheDocument();
        // Sin etiquetas de fuente por tarjeta (petición de Nico); los datos
        // de fuente siguen en la API, solo se van de la vista.
        expect(screen.queryByText(/Fuente yfinance/)).not.toBeInTheDocument();
        expect(screen.queryByText(/barrido del 2026-10-30/)).not.toBeInTheDocument();
    });


    it('margen y sugerido solo con dato: nada de «0,00 €» en todas', async () => {
        mockGet.mockResolvedValue({
            ...RESULT,
            items: [
                { ...RESULT.items[0], margin_of_safety: 0.5, margin_as_of: '2026-10-29', suggested_amount: 120, suggested_currency: 'EUR' },
                { ...RESULT.items[1], margin_of_safety: null, suggested_amount: null, suggested_currency: null },
            ],
        });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        expect(screen.getByText(/Margen de seguridad: 50/)).toBeInTheDocument();
        expect(screen.getByText(/Margen de seguridad: 50/)).not.toHaveTextContent(/valoración del/);
        expect(screen.getByText(/Sugerido este mes: 120,00/)).toBeInTheDocument();
        // «0,00» también está dentro de «120,00» y «50,00». Comprueba la
        // fila sin asignación en vez de buscar una subcadena en todo el radar.
        const other = screen.getByText('T01').closest('li')!;
        expect(other).not.toHaveTextContent(/Sugerido este mes|Margen de seguridad/);
        expect(other).toHaveTextContent('50,00 US$');
    });

    it('no inventa la fecha del margen y conserva un margen real de cero', async () => {
        mockGet.mockResolvedValue({
            ...RESULT,
            items: [
                { ...RESULT.items[0], margin_of_safety: 0.5, margin_as_of: null },
                { ...RESULT.items[1], margin_of_safety: 0, margin_as_of: '2026-10-27' },
            ],
        });
        render(<RadarDcaView />);
        expect((await screen.findByText('T04')).closest('li')).not.toHaveTextContent(/Margen de seguridad/);
        expect(screen.getByText('T01').closest('li')).toHaveTextContent(/Margen de seguridad: 0.*valoración del 27 oct 2026/);
    });

    it('badge con etiqueta única: nada de "4X · 4X DCA" duplicado', async () => {
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        // Una sola ocurrencia del label, sin la doble escritura anterior.
        expect(screen.getAllByText('4X DCA')).toHaveLength(1);
        expect(screen.getAllByText('1X DCA')).toHaveLength(1);
        expect(screen.queryByText(/· \dX DCA/)).not.toBeInTheDocument();
    });

    it('recorte: etiqueta única RECORTE LIGERO sin el artefacto "-1X"', async () => {
        mockGet.mockResolvedValue({
            ...RESULT,
            total: 1,
            items: [
                {
                    ...RESULT.items[0],
                    ticker: 'TRIM',
                    level: -1,
                    level_label: 'RECORTE LIGERO',
                    clear_price_signal: false,
                },
            ],
        });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('TRIM')).toBeInTheDocument());
        expect(screen.getByText('RECORTE LIGERO')).toBeInTheDocument();
        expect(screen.queryByText(/-1X/)).not.toBeInTheDocument();
    });

    it('sin level_label del backend: fallback "N X DCA" derivado del nivel', async () => {
        mockGet.mockResolvedValue({
            ...RESULT,
            total: 1,
            items: [{ ...RESULT.items[0], level: 2, level_label: null }],
        });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        expect(screen.getByText('2X DCA')).toBeInTheDocument();
    });

    it('pide la página 2 con los mismos filtros al pulsar Siguiente', async () => {
        mockGet.mockResolvedValue({ ...RESULT, has_more: true, total: 40 });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            { page: 2, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true },
        ));
    });

    it('vuelve a la página 1 al cambiar el filtro de nivel', async () => {
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        fireEvent.change(screen.getByRole('combobox', { name: 'Nivel' }), { target: { value: '4' } });
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            { page: 1, level: 4, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true },
        ));
    });

    it('calidad clara por defecto; desmarcarla la apaga y vuelve a la página 1', async () => {
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        // Por defecto se pide solo calidad/liquidez clara: sin filtro
        // encabezaban valores caídos 99-100% con ajuste dudoso.
        expect(mockGet).toHaveBeenCalledWith(
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true },
        );
        expect(screen.getByRole('checkbox', { name: 'Solo calidad clara' })).toBeChecked();
        fireEvent.click(screen.getByRole('checkbox', { name: 'Solo calidad clara' }));
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: false },
        ));
        expect(window.location.search).toContain('dcaQuality=0');
    });

    it('la cobertura cuadra y las excluidas por calidad son parte de las vigentes', async () => {
        // Auditoría: 1.000 evaluadas, 785 vigentes y 189 fuera declaradas
        // no cuadraban porque faltaban las 26 de precio dudoso.
        mockGet.mockResolvedValue({
            ...RESULT, total: 85,
            coverage: { universe: 1000, evaluated: 1000, ok: 785, invalid: 100, stale: 63, implausible: 26, penny: 26 },
            excluded: { quality: 700, implausible: 26, penny: 26 },
        });
        render(<RadarDcaView />);
        expect(await screen.findByText(/785 vigentes \+ 215 fuera = 1\.000 evaluadas de 1\.000 en el universo/)).toBeInTheDocument();
        const line = await screen.findByTestId('radar-dca-excluded');
        expect(line).toHaveTextContent(/deja fuera 700 de las 785 vigentes por calidad\/liquidez/);
        expect(line).toHaveTextContent(/26 por caída extrema sin precio verificado y 26 penny stocks/);
    });

    it.each(['2026-02-29', '2026-02-30'])('no atribuye cobertura a un cierre imposible (%s)', async (invalidDay) => {
        mockGet.mockResolvedValue({
            ...RESULT,
            coverage: { ...RESULT.coverage, stale: 1, latest_price_date: invalidDay, latest_scan_date: '2024-02-29' },
        });
        render(<RadarDcaView />);
        const coverage = await screen.findByText(/25 vigentes \+ 2 fuera/);
        expect(coverage).not.toHaveTextContent(invalidDay);
        expect(coverage).toHaveTextContent(/barrido/i);
        expect(coverage).toHaveTextContent(/29 feb 2024/i);
    });

    it('error honesto sin oportunidades inventadas cuando la acción falla', async () => {
        mockGet.mockRejectedValue(new Error('down'));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText(/No se pudo cargar el radar DCA/)).toBeInTheDocument());
        expect(screen.queryByText('T04')).not.toBeInTheDocument();
    });

    it('retira filas y cobertura durante otra consulta, y no las reactiva si falla', async () => {
        let fail!: (error: Error) => void;
        mockGet.mockResolvedValueOnce(RESULT).mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }));
        render(<RadarDcaView />);
        await screen.findByText(/25 vigentes \+ 1 fuera = 26 evaluadas de 27/);
        fireEvent.change(screen.getByRole('combobox', { name: 'Nivel' }), { target: { value: '4' } });
        expect(screen.queryByText(/25 vigentes \+ 1 fuera = 26 evaluadas de 27/)).not.toBeInTheDocument();
        expect(screen.queryByText('T04')).not.toBeInTheDocument();
        await act(async () => fail(new Error('down')));
        expect(await screen.findByRole('alert')).toHaveTextContent(/No se pudo cargar el radar DCA/);
        expect(screen.queryByText(/25 vigentes \+ 1 fuera = 26 evaluadas de 27/)).not.toBeInTheDocument();
    });

    it('defecto de calidad que excluye a todas (785/785): se apaga solo, avisa y no arranca vacío', async () => {
        // Producción: 785 vigentes + 215 fuera = 1.000 evaluadas, y el
        // defecto «Solo calidad clara» excluía a las 785: primera pantalla
        // vacía. Al quitarlo, las 785 vigentes son el total listado.
        const coverage = { universe: 1000, evaluated: 1000, ok: 785, invalid: 100, stale: 63, implausible: 26, penny: 26 };
        const emptied = {
            ...RESULT, total: 0, items: [], coverage, counts_by_level: {},
            excluded: { quality: 785, quality_base: 785, implausible: 26, penny: 26 },
            filter_counts: { current: 785, after_sector: 785, after_quality: 0, after_outside_tracked: null, total: 0 },
        };
        mockGet
            .mockResolvedValueOnce(emptied)
            .mockResolvedValueOnce({
                ...RESULT, total: 785, coverage,
                excluded: { quality: null, implausible: 26, penny: 26 },
            })
            .mockResolvedValue(emptied);
        render(<RadarDcaView />);
        // Sin vacío: se relee sin el defecto y se listan las vigentes.
        await screen.findByText('T04');
        expect(screen.queryByTestId('radar-dca-empty')).not.toBeInTheDocument();
        expect(mockGet).toHaveBeenNthCalledWith(1,
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true });
        expect(mockGet).toHaveBeenNthCalledWith(2,
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: false });
        // Etiqueta clara y conteos coherentes: 785 fuera por calidad en el
        // aviso, cobertura 785 + 215 = 1.000 y total listado 785.
        const banner = screen.getByTestId('radar-dca-quality-fallback');
        expect(banner).toHaveTextContent(/785 fuera por calidad\/liquidez/);
        expect(banner).toHaveTextContent(/No se presentan como calidad clara/);
        expect(screen.getByText(/785 vigentes \+ 215 fuera = 1\.000 evaluadas de 1\.000/)).toBeInTheDocument();
        expect(screen.getByText(/785 en total/)).toBeInTheDocument();
        // Casilla desmarcada sin falsear el filtro y sin fijar dcaQuality=0
        // (recargar re-deriva el aviso desde el defecto).
        const quality = screen.getByRole('checkbox', { name: 'Solo calidad clara' });
        expect(quality).not.toBeChecked();
        expect(window.location.search).not.toContain('dcaQuality');
        // Marcarla es elección manual: se respeta aunque vacíe, con su
        // explicación y dcaQuality=1 para que recargar no lo relaje.
        fireEvent.click(quality);
        const empty = await screen.findByTestId('radar-dca-empty');
        expect(empty).toHaveTextContent(/las 785 vigentes quedaron fuera por calidad\/liquidez/);
        expect(quality).toBeChecked();
        expect(window.location.search).toContain('dcaQuality=1');
        expect(mockGet).toHaveBeenLastCalledWith(
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true });
        expect(screen.queryByTestId('radar-dca-quality-fallback')).not.toBeInTheDocument();
    });

    it('reutiliza la página relajada del servidor sin segunda lectura', async () => {
        mockGet.mockResolvedValueOnce({ ...RESULT, auto_relaxed_quality_count: 25 });
        render(<RadarDcaView />);
        await screen.findByText('T04');
        expect(screen.getByTestId('radar-dca-quality-fallback')).toHaveTextContent(/25 fuera/);
        expect(screen.getByRole('checkbox', { name: 'Solo calidad clara' })).not.toBeChecked();
        expect(mockGet).toHaveBeenCalledTimes(1);
    });

    it('calidad clara manual en la URL (dcaQuality=1) se respeta aunque excluya a todas', async () => {
        window.history.replaceState(null, '', '/propicks?tab=oportunidades&dcaQuality=1');
        mockGet.mockResolvedValue({
            ...RESULT, total: 0, items: [],
            excluded: { quality: 25, quality_base: 25, implausible: 0 },
            filter_counts: { current: 25, after_sector: 25, after_quality: 0, after_outside_tracked: null, total: 0 },
        });
        render(<RadarDcaView />);
        const empty = await screen.findByTestId('radar-dca-empty');
        expect(empty).toHaveTextContent(/las 25 vigentes quedaron fuera por calidad\/liquidez/);
        expect(screen.getByRole('checkbox', { name: 'Solo calidad clara' })).toBeChecked();
        // Sin repliegue automático: una sola lectura, con el filtro pedido.
        expect(mockGet).toHaveBeenCalledTimes(1);
        expect(mockGet).toHaveBeenCalledWith(
            { page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true });
    });

    it('repliegue del defecto mantiene el resto de filtros manuales', async () => {
        // Nivel 4X elegido en la URL + defecto de calidad que vacía su
        // base: se relaja solo calidad, el nivel sigue aplicado.
        window.history.replaceState(null, '', '/propicks?tab=oportunidades&dcaLevel=4');
        mockGet
            .mockResolvedValueOnce({
                ...RESULT, total: 0, items: [],
                excluded: { quality: 25, quality_base: 25, implausible: 0 },
                filter_counts: { current: 25, after_sector: 25, after_quality: 0, after_outside_tracked: null, total: 0 },
            })
            .mockResolvedValue(RESULT);
        render(<RadarDcaView />);
        await screen.findByText('T04');
        expect(mockGet).toHaveBeenNthCalledWith(2,
            { page: 1, level: 4, sector: null, outsideTracked: false, qualityClear: false });
        expect(screen.getByTestId('radar-dca-quality-fallback')).toHaveTextContent(/25 fuera por calidad\/liquidez/);
        expect(screen.getByRole('combobox', { name: 'Nivel' })).toHaveValue('4');
    });

    it('vacío sin barrido: lo dice y no culpa a los filtros', async () => {
        mockGet.mockResolvedValue({ ...RESULT, total: 0, items: [], coverage: { universe: 27, evaluated: 0, ok: 0, invalid: 0, stale: 27 } });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByTestId('radar-dca-empty')).toBeInTheDocument());
        expect(screen.getByText(/no hay barrido DCA vigente/)).toBeInTheDocument();
    });

    it('vacío sin ninguna válida: conteos por causa y sin botón de quitar filtros', async () => {
        // ok=0: quitar filtros no revela nada; se explica por inválidas,
        // antiguas y precio ajustado no plausible, no se culpa al filtro.
        mockGet.mockResolvedValue({
            ...RESULT, total: 0, items: [], counts_by_level: {},
            coverage: { universe: 100, evaluated: 90, ok: 0, invalid: 40, stale: 13, implausible: 37 },
            excluded: { quality: 0, implausible: 37 },
        });
        render(<RadarDcaView />);
        const empty = await screen.findByTestId('radar-dca-empty');
        expect(empty).toHaveTextContent(/40 son inválidas, 13 tienen el cierre o el barrido antiguo y 37 quedaron fuera/);
        expect(screen.queryByRole('button', { name: 'Quitar filtros' })).not.toBeInTheDocument();
    });

    it('con calidad apagada no cuenta un «0 por calidad» que no se aplicó', async () => {
        mockGet.mockResolvedValue({ ...RESULT, excluded: { quality: null, implausible: 37 } });
        render(<RadarDcaView />);
        const line = await screen.findByTestId('radar-dca-excluded');
        expect(line).toHaveTextContent(/37 por caída extrema sin precio verificado/);
        expect(line).not.toHaveTextContent(/0 por calidad/);
    });

    it('no pinta caída del 99 % ni precio 0,00 y declara la señal sin fecha', async () => {
        mockGet.mockResolvedValue({
            ...RESULT, total: 1,
            items: [{ ...RESULT.items[0], drawdown: 0.999, sma_gap: 0.99, close: 0, signal_date: null, price_date: null }],
        });
        render(<RadarDcaView />);
        const card = (await screen.findByText('T04')).closest('li')!;
        expect(card).not.toHaveTextContent(/99 %|100 %|0,00/);
        expect(card).toHaveTextContent(/Sin precio válido/);
        expect(card).toHaveTextContent(/sin fecha de señal/);
    });

    it('vacío con filtro: ofrece quitar filtros y vuelve a consultar sin ellos', async () => {
        mockGet.mockResolvedValue({ ...RESULT, total: 0, items: [] });
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByTestId('radar-dca-empty')).toBeInTheDocument());
        fireEvent.change(screen.getByRole('combobox', { name: 'Nivel' }), { target: { value: '4' } });
        const clear = await screen.findByRole('button', { name: 'Quitar filtros' });
        expect(screen.getByText(/Sin oportunidades con estos filtros/)).toBeInTheDocument();
        fireEvent.click(clear);
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            expect.objectContaining({ level: null, sector: null, outsideTracked: false, qualityClear: false })));
    });

    it('página sin filas pero con total: no culpa a los filtros y vuelve a la primera', async () => {
        // URL guardada/compartida o barrido encogido: hay candidatos con
        // estos filtros, la página pedida es la que ya no tiene filas.
        mockGet.mockResolvedValue({ ...RESULT, total: 25, page: 9, items: [] });
        render(<RadarDcaView />);
        const empty = await screen.findByTestId('radar-dca-empty');
        expect(empty).toHaveTextContent(/Hay 25 oportunidades con estos filtros, pero esta página ya no tiene filas/);
        expect(screen.queryByRole('button', { name: 'Quitar filtros' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Ver primera página' }));
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            expect.objectContaining({ page: 1 })));
    });

    it('vacío por calidad con otro filtro activo: cuenta las excluidas sin prometer que quitar solo calidad baste', async () => {
        mockGet.mockResolvedValueOnce(RESULT)
            .mockResolvedValue({
                ...RESULT, total: 0, items: [],
                excluded: { quality: 25, quality_base: 25, implausible: 2 },
                filter_counts: { current: 25, after_sector: 25, after_quality: 0, after_outside_tracked: null, total: 0 },
            });
        render(<RadarDcaView />);
        await screen.findByText('T04');
        fireEvent.change(screen.getByRole('combobox', { name: 'Nivel' }), { target: { value: '4' } });
        const empty = await screen.findByTestId('radar-dca-empty');
        await waitFor(() => expect(empty).toHaveTextContent(/25 valores quedaron fuera por calidad\/liquidez/));
        await waitFor(() => expect(empty).toHaveTextContent(/Además hay otros filtros activos/));
        expect(screen.getByRole('button', { name: 'Quitar filtros' })).toBeInTheDocument();
    });

    it('vacío por nivel tras calidad: no culpa a calidad si ese paso dejó filas', async () => {
        // Calidad excluyó 20 de 25, pero dejó 5 (todas 1X): quien vacía es
        // el nivel 4X elegido. Culpar a calidad mandaba a quitar el filtro
        // equivocado y prometía vigentes que el nivel seguía tapando.
        mockGet.mockResolvedValueOnce(RESULT).mockResolvedValue({
            ...RESULT, total: 0, items: [], counts_by_level: { '1': 5 },
            excluded: { quality: 20, quality_base: 25, implausible: 0 },
            filter_counts: { current: 25, after_sector: 25, after_quality: 5, after_outside_tracked: null, total: 0 },
        });
        render(<RadarDcaView />);
        await screen.findByText('T04');
        fireEvent.change(screen.getByRole('combobox', { name: 'Nivel' }), { target: { value: '4' } });
        const empty = await screen.findByTestId('radar-dca-empty');
        await waitFor(() => expect(empty).toHaveTextContent(/Sin oportunidades con estos filtros\. El resto del universo/));
        expect(empty).not.toHaveTextContent(/quedaron fuera por calidad/);
        expect(screen.getByRole('button', { name: 'Quitar filtros' })).toBeInTheDocument();
    });

    it('el error de carga distingue vacío de fallo y ofrece reintentar', async () => {
        mockGet.mockRejectedValueOnce(new Error('down')).mockResolvedValueOnce(RESULT);
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText(/No se pudo cargar el radar DCA/)).toBeInTheDocument());
        // El vacío real usa otro texto: el error nunca dice «sin oportunidades».
        expect(screen.queryByText(/Sin oportunidades vigentes/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(screen.getByText('T04')).toBeInTheDocument());
        expect(mockGet).toHaveBeenCalledTimes(2);
    });

    it('descarta filas de una respuesta antigua que amplió el filtro de calidad', async () => {
        mockGet.mockResolvedValue({
            ...RESULT,
            coverage: { universe: 31, evaluated: 30, ok: 25, invalid: 1, stale: 0, implausible: 1, penny: 3 },
            excluded: { quality: 2, implausible: 1, penny: 3, quality_fallback: true },
        });
        render(<RadarDcaView />);
        await screen.findByTestId('radar-dca-empty');
        expect(screen.queryByText('T04')).not.toBeInTheDocument();
        expect(screen.getByTestId('radar-dca-excluded')).toHaveTextContent(/3 penny stocks/);
        expect(screen.getByRole('checkbox', { name: 'Solo calidad clara' })).toBeChecked();
        expect(mockGet).toHaveBeenCalledTimes(1);
    });

    it('buscador por ticker o empresa: aplica dcaQ sin paginar a ciegas', async () => {
        render(<RadarDcaView />);
        await screen.findByText('T04');
        fireEvent.change(screen.getByLabelText(/Buscar en oportunidades DCA/), { target: { value: 'T04' } });
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            expect.objectContaining({ q: 'T04', page: 1 }),
        ));
        expect(window.location.search).toContain('dcaQ=T04');
    });
});
