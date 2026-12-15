import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ServiceStatus from '@/components/support/ServiceStatus';
import type { ServiceComponents } from '@/lib/system/backend-status-probe';

const ALL_OK: ServiceComponents = {
    web: 'ok',
    engine: 'ok',
    database: 'ok',
    schema: 'ok',
    scheduler: 'ok',
    redis: 'ok',
    search: 'ok',
    storage: 'ok',
    pool: 'ok',
    queues: 'ok',
    news: 'ok',
    notifications: 'ok',
    providers: 'ok',
    embeddings: 'ok',
    llm: 'ok',
};

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('ServiceStatus: estado por componente en /estado', () => {
    it('pinta agregado y cada componente con su estado', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({
                status: 'degraded',
                components: { ...ALL_OK, redis: 'degraded' },
            }),
        ));
        render(
            <ServiceStatus
                initialStatus="degraded"
                initialComponents={{ ...ALL_OK, redis: 'degraded' }}
            />,
        );
        expect(screen.getByText(/Degradado:/)).toBeInTheDocument();
        expect(screen.getByText('Estado por componente')).toBeInTheDocument();
        expect(screen.getByText('Motor de datos')).toBeInTheDocument();
        expect(screen.getByText('Caché')).toBeInTheDocument();
        expect(screen.getByText('Inteligencia artificial')).toBeInTheDocument();
        expect(screen.getByText('Ingesta de noticias')).toBeInTheDocument();
        expect(screen.getByText('Notificaciones')).toBeInTheDocument();
        expect(screen.getByText('Proveedores de datos')).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    // Antes: si el refresco fallaba se conservaba el estado del SSR, así
    // que un «Operativo» podía quedarse en pantalla tras la caída.
    it('refresco con 502 sin contrato: deja de decir Operativo y pasa a Caído', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            new Response('<html>Bad Gateway</html>', { status: 502 }),
        ));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        expect(screen.getByText(/Operativo:/)).toBeInTheDocument();
        await waitFor(() => expect(screen.getByText(/Caído:/)).toBeInTheDocument());
        expect(screen.queryByText(/Operativo:/)).not.toBeInTheDocument();
    });

    it('refresco sin red: desconocido, nunca el ok anterior', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await waitFor(() =>
            expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument(),
        );
    });

    // La hora de /estado es la de Madrid (CET/CEST) en servidor y cliente:
    // 16:31 UTC en diciembre son las 17:31 CET, no las 16:31 del servidor.
    it.each([false, true])('la última comprobación se pinta en hora de Madrid y explica persistent=%s', async (persistent) => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components: ALL_OK }),
        ));
        render(
            <ServiceStatus
                initialStatus="ok"
                initialComponents={ALL_OK}
                initialHistory={{
                    since: '2026-12-14T16:31:39.000Z',
                    checkedAt: '2026-12-14T16:31:39.000Z',
                    checks: 1,
                    okChecks: 1,
                    persistent,
                    transitions: [{ status: 'ok', at: '2026-12-14T16:31:39.000Z' }],
                }}
            />,
        );
        expect(screen.getByText(/Última comprobación:.*17:31 CET/)).toBeInTheDocument();
        const memory = /Registro en memoria del proceso/;
        const saved = /Registro guardado en el servidor/;
        expect(screen.getByText(persistent ? saved : memory)).toBeInTheDocument();
        expect(screen.queryByText(persistent ? memory : saved)).not.toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('IA y tareas degradadas: lo explica en texto, no solo con el punto', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({
                status: 'degraded',
                components: { ...ALL_OK, llm: 'degraded', scheduler: 'unknown' },
            }),
        ));
        const { container } = render(
            <ServiceStatus
                initialStatus="degraded"
                initialComponents={{ ...ALL_OK, llm: 'degraded', scheduler: 'unknown' }}
            />,
        );
        expect(screen.getByText(/inteligencia artificial no está operativa/i)).toBeInTheDocument();
        expect(screen.getByText(/tareas programadas.*no constan recientes/i)).toBeInTheDocument();
        expect(container.innerHTML).not.toContain('amber');
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('IA sin comprobar no es IA caída, y dice qué pantallas toca', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components: { ...ALL_OK, llm: 'unknown' } }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialComponents={{ ...ALL_OK, llm: 'unknown' }} />);
        expect(screen.getByText(/No se pudo comprobar la inteligencia artificial/)).toBeInTheDocument();
        expect(screen.queryByText(/inteligencia artificial no está operativa/i)).not.toBeInTheDocument();
        expect(screen.getByText(/si fallara, afectaría a: Cerebro, tesis con IA/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('IA caída con otro componente degradado: no dice que el resto sigue disponible', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components: { ...ALL_OK, llm: 'degraded', redis: 'degraded' } }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialComponents={{ ...ALL_OK, llm: 'degraded', redis: 'degraded' }} />);
        expect(screen.getByText(/no todo el resto del servicio está disponible/)).toBeInTheDocument();
        expect(screen.queryByText(/El resto del servicio sigue disponible/)).not.toBeInTheDocument();
        expect(screen.getByText(/Afecta a: velocidad de Inicio, Cartera y ficha/)).toBeInTheDocument();
        expect(screen.getByText(/Afecta a: Cerebro, tesis con IA y resúmenes de noticias/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('IA caída y resto comprobado ok: sí puede decir que el resto sigue disponible', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components: { ...ALL_OK, llm: 'degraded' } }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialComponents={{ ...ALL_OK, llm: 'degraded' }} />);
        expect(screen.getByText(/El resto del servicio sigue disponible/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    // Cajas negras/vacías (auditoría 2026-12-14): si el refresco falla, la
    // lista por componente desaparecía y el panel oscuro quedaba vacío; y
    // con checks=0 el historial ni se pintaba. Ahora cada fila dice
    // «Sin comprobar» y el historial se explica en texto.
    it('refresco fallido: la lista sigue, cada componente «Sin comprobar»', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await waitFor(() =>
            expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument(),
        );
        expect(screen.getByText('Estado por componente')).toBeInTheDocument();
        expect(screen.getByText('Motor de datos')).toBeInTheDocument();
        expect(screen.getAllByText('Sin comprobar').length).toBeGreaterThan(0);
        expect(screen.queryByText('Operativo')).not.toBeInTheDocument();
    });

    it('historial sin comprobaciones ni transiciones: título y explicación, sin lista vacía', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components: ALL_OK }),
        ));
        const { container } = render(
            <ServiceStatus
                initialStatus="ok"
                initialComponents={ALL_OK}
                initialHistory={{
                    since: null,
                    checkedAt: null,
                    checks: 0,
                    okChecks: 0,
                    persistent: false,
                    transitions: [],
                }}
            />,
        );
        expect(screen.getByText('Historial reciente')).toBeInTheDocument();
        expect(screen.getByText(/Registro en memoria del proceso/)).toBeInTheDocument();
        expect(container.querySelectorAll('ul')).toHaveLength(1);
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });
});
