import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { OnlineBanner } from '@/components/OnlineBanner';
import { isProviderDataRoute, ServiceStatusBanner } from '@/components/system/ServiceStatusBanner';
import { createTranslator } from '@/lib/i18n/translate';

let mockPathname = '/inicio';
vi.mock('next/navigation', () => ({ usePathname: () => mockPathname }));

const t = createTranslator('es');
const labels = {
    degraded: t('help.status.degraded'),
    unknown: t('help.status.unknown'),
    details: t('help.status.link'),
};

const retry = () => screen.getByRole('button', { name: 'Reintentar' });

/** El aviso global y /estado comparten sonda. Una comprobación parcial
 * no significa que el motor se haya caído o que el navegador esté sin red. */
describe('ServiceStatusBanner', () => {
    let visibility: DocumentVisibilityState;
    const probe = vi.fn<typeof fetch>();
    const show = async () => {
        await act(async () => { render(<ServiceStatusBanner {...labels} />); });
    };

    beforeEach(() => {
        vi.useFakeTimers();
        visibility = 'visible';
        vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
        vi.stubGlobal('fetch', probe.mockReset());
        mockPathname = '/inicio';
        window.sessionStorage.clear();
        window.localStorage.clear();
    });

    afterEach(() => {
        vi.useRealTimers();
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    it('oculta no sondea; al volver a visible comprueba al instante', async () => {
        probe.mockImplementation(async () => Response.json({ status: 'down' }, { status: 503 }));
        await show();
        expect(probe).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('status')).toHaveTextContent(t('ui.system.maintenanceBanner'));

        visibility = 'hidden';
        await act(async () => { await vi.advanceTimersByTimeAsync(180_000); });
        expect(probe).toHaveBeenCalledTimes(1);

        visibility = 'visible';
        await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(probe).toHaveBeenCalledTimes(2);

        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(probe).toHaveBeenCalledTimes(3);
    });

    it('si la pestaña se abre oculta no gasta red y cancela el sondeo al desmontar', async () => {
        visibility = 'hidden';
        const pending = Promise.withResolvers<Response>();
        probe.mockReturnValueOnce(pending.promise);
        const { unmount } = render(<ServiceStatusBanner {...labels} />);
        expect(probe).not.toHaveBeenCalled();
        visibility = 'visible';
        act(() => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(probe).toHaveBeenCalledTimes(1);
        const signal = probe.mock.calls[0][1]?.signal;
        expect(signal?.aborted).toBe(false);
        unmount();
        expect(signal?.aborted).toBe(true);
        await act(async () => { pending.resolve(Response.json({ status: 'degraded' })); });
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(probe).toHaveBeenCalledTimes(1);
    });

    it('HTTP 200 degradado no anuncia una caída, enlaza al detalle y se retira al recuperar', async () => {
        probe.mockResolvedValueOnce(Response.json({ status: 'degraded', reason: 'providers' }))
            .mockResolvedValueOnce(Response.json({ status: 'ok' }));
        await show();
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent(labels.degraded);
        expect(status).not.toHaveTextContent(/no responde|Fallo detectado|providers/);
        expect(screen.getByRole('link', { name: labels.details })).toHaveAttribute('href', '/estado');
        await act(async () => { fireEvent.click(retry()); });
        expect(probe).toHaveBeenCalledTimes(2);
        expect(status).toBeEmptyDOMElement();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('la hora es el since del servidor en hora de Madrid, no la de esta pestaña', async () => {
        // 15:35 UTC = 16:35 CET. Antes se pintaba la primera detección de
        // la pestaña en su zona: en un navegador UTC salía una hora menos
        // que en /estado y al recargar «empezaba» de nuevo.
        vi.setSystemTime(new Date('2026-12-17T16:00:00Z'));
        probe.mockResolvedValueOnce(Response.json(
            { status: 'down', since: '2026-12-17T15:35:00.000Z' }, { status: 503 }))
            .mockResolvedValueOnce(Response.json({ status: 'degraded' }))
            .mockResolvedValueOnce(Response.json(
                { status: 'down', since: '2026-12-17T15:58:00.000Z' }, { status: 503 }));
        await show();
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent('Aviso desde las 16:35 CET.');
        expect(status).not.toHaveTextContent('15:35');
        // Sin since del servidor no se inventa hora alguna.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(status).toHaveTextContent(labels.degraded);
        expect(status).not.toHaveTextContent(/Aviso desde/);
        // Una caída nueva trae su propio since, no hereda el anterior.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(status).toHaveTextContent('Aviso desde las 16:58 CET.');
    });

    it('un since de otro día lleva fecha; uno futuro se descarta', async () => {
        vi.setSystemTime(new Date('2026-12-17T16:00:00Z'));
        probe.mockResolvedValueOnce(Response.json(
            { status: 'degraded', since: '2026-12-15T15:35:00.000Z' }))
            .mockResolvedValueOnce(Response.json(
                { status: 'degraded', since: '2026-12-17T17:00:00.000Z' }));
        await show();
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent(/Aviso desde las 15 dic, 16:35 CET\./);
        await act(async () => { fireEvent.click(retry()); });
        expect(status).not.toHaveTextContent(/Aviso desde/);
    });

    it('un sondeo ilegible suelto no sustituye el degradado conocido; dos seguidos sí', async () => {
        // Timeout transitorio entre degradados: la banda alternaba
        // degradado -> «sin comprobar» -> degradado cada minuto.
        probe.mockResolvedValueOnce(Response.json({ status: 'degraded' }))
            .mockRejectedValueOnce(new TypeError('network'))
            .mockRejectedValueOnce(new TypeError('network'));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toHaveTextContent(labels.unknown);
    });

    it('un error de red o una respuesta ilegible no se convierten en una caída confirmada', async () => {
        // Primer pintado honesto: sin estado previo, una sola lectura
        // ilegible no pinta «sin comprobar» todavía; el reintento corto
        // (o el manual) confirma antes de anunciar nada.
        probe.mockRejectedValueOnce(new TypeError('network'))
            .mockResolvedValueOnce(new Response('not JSON'));
        await show();
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(probe).toHaveBeenCalledTimes(2);
        expect(screen.getByRole('status')).toHaveTextContent(labels.unknown);
        expect(screen.getByRole('status')).not.toHaveTextContent(t('ui.system.maintenanceBanner'));
    });

    it('un 502 del proxy sin contrato no es una caída: sin comprobar tras confirmar', async () => {
        probe.mockResolvedValue(new Response('<html>Bad Gateway</html>', { status: 502 }));
        await show();
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(screen.getByRole('status')).toHaveTextContent(labels.unknown);
        expect(screen.getByRole('status')).not.toHaveTextContent(t('ui.system.maintenanceBanner'));
    });

    it('el reintento conserva el foco y no se solapa con otro clic ni con el sondeo', async () => {
        const pending = Promise.withResolvers<Response>();
        probe.mockResolvedValueOnce(Response.json({ status: 'degraded' }))
            .mockReturnValueOnce(pending.promise);
        await show();
        const button = retry();
        button.focus();
        fireEvent.click(button);
        expect(button).toHaveAttribute('aria-busy', 'true');
        expect(button).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(button);
        act(() => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(probe).toHaveBeenCalledTimes(2);
        await act(async () => { pending.resolve(Response.json({ status: 'down' }, { status: 503 })); });
        expect(button).toHaveAttribute('aria-busy', 'false');
        expect(button).toHaveFocus();
        expect(screen.getByRole('status')).toHaveTextContent(t('ui.system.maintenanceBanner'));
    });

    it('solo la IA degradada (cuota) no pinta la banda global; el aviso va donde se usa la IA', async () => {
        probe.mockResolvedValue(Response.json({
            status: 'degraded', reason: 'llm',
            components: { web: 'ok', engine: 'ok', database: 'ok', llm: 'degraded' },
        }));
        await show();
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('IA degradada junto a proveedores pinta la banda nombrando precios y la hora del aviso', async () => {
        vi.setSystemTime(new Date('2026-12-17T16:00:00Z'));
        probe.mockResolvedValue(Response.json({
            status: 'degraded', reason: 'providers', since: '2026-12-17T15:35:00.000Z',
            components: { web: 'ok', engine: 'ok', providers: 'degraded', llm: 'degraded' },
        }));
        await show();
        // Mensaje específico (precios/fundamentales), no el genérico, y
        // con desde cuándo consta en el servidor: sin ello parecía eterno.
        expect(screen.getByRole('status')).toHaveTextContent(t('ui.system.providersDegraded'));
        expect(screen.getByRole('status')).not.toHaveTextContent(labels.degraded);
        expect(screen.getByRole('status')).toHaveTextContent('Aviso desde las 16:35 CET.');
    });

    it('con detalle real nombra el proveedor y el motivo, no «con limitaciones» a secas', async () => {
        probe.mockResolvedValue(Response.json({
            status: 'degraded',
            components: { web: 'ok', engine: 'ok', providers: 'degraded', llm: 'ok' },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' }],
        }));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(/Yahoo Finance \(límite de peticiones\) con limitaciones/);
        expect(screen.getByRole('status')).toHaveTextContent(/última copia guardada/);
        expect(screen.getByRole('link', { name: labels.details })).toHaveAttribute('href', '/estado');
    });

    it('degradado no solo de proveedores también nombra la causa conocida', async () => {
        // Otro componente degradado además de proveedores: antes el
        // detalle del proveedor se tiraba y el banner quedaba genérico
        // sin causa accionable.
        probe.mockResolvedValue(Response.json({
            status: 'degraded',
            components: { web: 'ok', engine: 'ok', database: 'degraded', providers: 'degraded', llm: 'ok' },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'circuit_open' }],
        }));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        expect(screen.getByRole('status')).toHaveTextContent(/Yahoo Finance \(fallando, en pausa\) con limitaciones/);
    });

    it('sin red solo avisa OnlineBanner; al reconectar revalida sin esperar un minuto', async () => {
        const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
        probe.mockResolvedValueOnce(Response.json({ status: 'degraded' }));
        await act(async () => { render(<><OnlineBanner /><ServiceStatusBanner {...labels} /></>); });
        // Sin red solo existe la región de OnlineBanner: la banda de
        // estado ni se monta, así que no compiten dos avisos.
        expect(screen.getAllByRole('status').map((region) => region.textContent))
            .toEqual([expect.stringContaining('Sin conexión')]);
        expect(probe).not.toHaveBeenCalled();
        online.mockReturnValue(true);
        await act(async () => { window.dispatchEvent(new Event('online')); });
        expect(probe).toHaveBeenCalledTimes(1);
        // Con red conviven las dos regiones vivas permanentes, pero solo
        // una anuncia: la de conexión queda vacía (sr-only) y la de
        // estado lleva el degradado. Pedir «el» role=status a secas
        // era ambiguo y no comprobaba cuál de las dos hablaba.
        expect(screen.getAllByRole('status').map((region) => region.textContent))
            .toEqual(['', labels.degraded]);
        online.mockReturnValue(false);
        await act(async () => { window.dispatchEvent(new Event('offline')); });
        expect(screen.getAllByRole('status').map((region) => region.textContent))
            .toEqual([expect.stringContaining('Sin conexión')]);
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });
    it('el aviso de limitaciones se puede cerrar de forma persistente y una caída lo reabre', async () => {
        probe.mockResolvedValueOnce(Response.json({ status: 'degraded' }))
            .mockResolvedValueOnce(Response.json({ status: 'degraded' }))
            .mockResolvedValueOnce(Response.json({ status: 'down' }, { status: 503 }));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Cerrar' })); });
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        // El sondeo con el mismo degradado no lo resucita.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        // Una caída real sí vuelve a pintarse y no ofrece cierre.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toHaveTextContent(t('ui.system.maintenanceBanner'));
        expect(screen.queryByRole('button', { name: 'Cerrar' })).not.toBeInTheDocument();
    });
    it('cerrar un degradado no esconde el siguiente incidente del mismo tipo', async () => {
        // Cierre del incidente de las 10:00, recuperación y un degradado
        // nuevo a las 18:00: con la firma solo por tipo, el segundo
        // nacía ya cerrado en localStorage y no avisaba más.
        probe.mockResolvedValueOnce(Response.json(
                { status: 'degraded', since: '2026-12-17T09:00:00.000Z' }))
            .mockResolvedValueOnce(Response.json(
                { status: 'degraded', since: '2026-12-17T09:00:00.000Z' }))
            .mockResolvedValueOnce(Response.json({ status: 'ok' }))
            .mockResolvedValueOnce(Response.json(
                { status: 'degraded', since: '2026-12-17T17:00:00.000Z' }));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Cerrar' })); });
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        // El mismo incidente (mismo since) no resucita al sondear.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        // Recuperación: retira el cierre guardado.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        expect(window.localStorage.getItem('gerarai:service-banner-dismissed')).toBeNull();
        // Incidente nuevo del mismo tipo: vuelve a avisar.
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
    });


    it('isProviderDataRoute: precio/fundamentales sí; comunidad/ajustes/biblioteca/moderación no', () => {
        for (const path of ['/', '/inicio', '/portfolio', '/watchlist', '/stocks/AAPL',
            '/research/ASTS', '/research/ASTS/tesis', '/empresa/ASTS', '/mercados',
            '/screener', '/en/inicio', '/en/research/ASTS']) {
            expect(isProviderDataRoute(path), path).toBe(true);
        }
        for (const path of ['/comunidad', '/comunidad/inversor/ana', '/settings',
            '/settings/perfil', '/knowledge', '/moderacion', '/estado',
            '/research/news', '/research/sources', '/research/assistant',
            '/research/ASTS/foro', '/inversores/cartas', null]) {
            expect(isProviderDataRoute(path), String(path)).toBe(false);
        }
    });

    it('solo proveedores degradados: avisa en precio/fundamentales, no en comunidad/ajustes/biblioteca/moderación', async () => {
        probe.mockResolvedValue(Response.json({
            status: 'degraded', since: '2026-12-17T15:35:00.000Z',
            components: { web: 'ok', engine: 'ok', providers: 'degraded', llm: 'ok' },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' }],
        }));
        mockPathname = '/comunidad';
        const { rerender } = render(<ServiceStatusBanner {...labels} />);
        await act(async () => {});
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        for (const path of ['/settings', '/knowledge', '/moderacion']) {
            mockPathname = path;
            rerender(<ServiceStatusBanner {...labels} />);
            expect(screen.getByRole('status'), path).toBeEmptyDOMElement();
        }
        mockPathname = '/stocks/AAPL';
        rerender(<ServiceStatusBanner {...labels} />);
        expect(screen.getByRole('status')).toHaveTextContent(/Yahoo Finance \(límite de peticiones\)/);
        expect(screen.getByRole('status')).toHaveTextContent(/proveedor de respaldo o la última copia guardada/);
        expect(screen.getByRole('status')).toHaveTextContent(/fecha declarada en cada pantalla/);
    });

    it('degradado genérico y caída siguen globales fuera de rutas de precio', async () => {
        mockPathname = '/comunidad';
        probe.mockResolvedValueOnce(Response.json({
            status: 'degraded',
            components: { web: 'ok', engine: 'ok', database: 'degraded', providers: 'degraded', llm: 'ok' },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'circuit_open' }],
        })).mockResolvedValueOnce(Response.json({ status: 'down' }, { status: 503 }));
        await show();
        expect(screen.getByRole('status')).toHaveTextContent(labels.degraded);
        mockPathname = '/settings';
        await act(async () => { fireEvent.click(retry()); });
        expect(screen.getByRole('status')).toHaveTextContent(t('ui.system.maintenanceBanner'));
    });

    it('el cierre persiste al remontar con la misma firma y un since nuevo reabre', async () => {
        const incident = (since: string) => Response.json({
            status: 'degraded', since,
            components: { web: 'ok', engine: 'ok', providers: 'degraded', llm: 'ok' },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' }],
        });
        probe.mockResolvedValue(incident('2026-12-17T09:00:00.000Z'));
        const first = render(<ServiceStatusBanner {...labels} />);
        await act(async () => {});
        expect(screen.getByRole('status')).toHaveTextContent(/Yahoo Finance/);
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Cerrar' })); });
        expect(window.localStorage.getItem('gerarai:service-banner-dismissed'))
            .toContain('yahoo_finance:rate_limited:2026-12-17T09:00:00.000Z');
        first.unmount();
        // Remontaje (otra pestaña/visita) con el mismo incidente: cerrado.
        const second = render(<ServiceStatusBanner {...labels} />);
        await act(async () => {});
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        second.unmount();
        // Mismo proveedor y motivo, since nuevo: es otro incidente.
        probe.mockResolvedValue(incident('2026-12-17T17:00:00.000Z'));
        render(<ServiceStatusBanner {...labels} />);
        await act(async () => {});
        expect(screen.getByRole('status')).toHaveTextContent(/Yahoo Finance/);
    });

    it('no aborta a los 5 s: el presupuesto cliente contiene al servidor (8 s)', async () => {
        // La sonda servidor puede tardar hasta 5 s bajo presión de
        // pool; abortar justo ahí pintaba «sin comprobar» sobre una
        // respuesta válida a punto de llegar.
        const pending = Promise.withResolvers<Response>();
        probe.mockReturnValueOnce(pending.promise);
        await show();
        const signal = probe.mock.calls[0][1]?.signal;
        await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
        expect(signal?.aborted).toBe(false);
        await act(async () => { await vi.advanceTimersByTimeAsync(3_000); });
        expect(signal?.aborted).toBe(true);
        await act(async () => { pending.resolve(Response.json({ status: 'ok' })); });
    });
});
