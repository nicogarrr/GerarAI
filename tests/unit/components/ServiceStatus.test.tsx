import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ServiceStatus from '@/components/support/ServiceStatus';
import type { ServiceComponents } from '@/lib/system/backend-status-probe';

const ALL_OK: ServiceComponents = {
    web: 'ok',
    auth: 'ok',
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
    // Capturas 2026-12-15: proveedores e IA degradados, resto operativo.
    // Antes: titular genérico «Degradado: algún componente…», nota que
    // especulaba con la cuota y 13 filas «Operativo» con jerga. Ahora:
    // limitaciones nombradas con sus pantallas, resto en una línea y
    // causa no afirmada porque la sonda no la distingue.
    it('proveedores e IA degradados: limitaciones nombradas, resto compacto', async () => {
        const components = { ...ALL_OK, providers: 'degraded' as const, llm: 'degraded' as const };
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialComponents={components} />);
        expect(screen.getByText('Funcionando con limitaciones')).toBeInTheDocument();
        expect(screen.getByText(/Con limitaciones: Proveedores de datos \(degradado\) e Inteligencia artificial \(degradado\)\. El resto \(14 de 16\) está operativo\./)).toBeInTheDocument();
        expect(screen.getByText('Necesita atención')).toBeInTheDocument();
        expect(screen.getByText(/Afecta a: precios y fundamentales de Inicio, Cartera, ficha y Watchlist/)).toBeInTheDocument();
        expect(screen.getByText(/Afecta a: Cerebro, tesis con IA y resúmenes de noticias/)).toBeInTheDocument();
        expect(screen.getByText(/no distingue la causa \(cuota, límites del proveedor u otro fallo\)/)).toBeInTheDocument();
        expect(screen.queryByText(/cuota del proveedor agotada/)).not.toBeInTheDocument();
        // El resto operativo es UNA línea, no 13 filas repetidas.
        expect(screen.getByText(/^Operativo \(14 de 16\): Página web, Inicio de sesión, Motor de datos/)).toBeInTheDocument();
        expect(screen.getAllByText('Degradado')).toHaveLength(2);
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('todo operativo: una línea compacta, sin lista de 16 filas', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components: ALL_OK }),
        ));
        const { container } = render(
            <ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />,
        );
        expect(screen.getByText(/Operativo: todos los componentes/)).toBeInTheDocument();
        expect(screen.getByText(/^Operativo \(16 de 16\):/)).toBeInTheDocument();
        expect(container.querySelectorAll('li')).toHaveLength(0);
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
        expect(screen.getByText(/^Sin comprobar: Página web/)).toBeInTheDocument();
    });

    it('refresco sin red: desconocido, nunca el ok anterior', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await waitFor(() =>
            expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument(),
        );
        expect(screen.getByText(/^Sin comprobar:/)).toBeInTheDocument();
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
        expect(screen.getByText(/Última comprobación:.*17:31 CET \(hora de Madrid\)/)).toBeInTheDocument();
        const memory = /Registro desde el último despliegue/;
        const saved = /Registro guardado entre despliegues/;
        expect(screen.getByText(persistent ? saved : memory)).toBeInTheDocument();
        expect(screen.queryByText(persistent ? memory : saved)).not.toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    // Login degradado con agregado ok (sonda anterior/inconsistente): el
    // titular no dice «Operativo» y nombra el inicio de sesión.
    it('inicio de sesión degradado: titular con limitaciones, nunca Operativo', async () => {
        const components = { ...ALL_OK, auth: 'degraded' as const };
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components }),
        ));
        render(<ServiceStatus initialStatus="ok" initialComponents={components} />);
        expect(screen.getByText('Funcionando con limitaciones')).toBeInTheDocument();
        expect(screen.queryByText(/Operativo: todos/)).not.toBeInTheDocument();
        expect(screen.getByText(/Con limitaciones: Inicio de sesión \(degradado\)/)).toBeInTheDocument();
        expect(screen.getByText(/Afecta a: entrar en tu cuenta/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('IA sin comprobar no es IA caída, y dice qué pantallas tocaría', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components: { ...ALL_OK, llm: 'unknown' } }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialComponents={{ ...ALL_OK, llm: 'unknown' }} />);
        expect(screen.getByText('Funcionando con limitaciones')).toBeInTheDocument();
        expect(screen.getByText(/Inteligencia artificial \(sin comprobar\)/)).toBeInTheDocument();
        expect(screen.getByText(/si fallara, afectaría a: Cerebro, tesis con IA/)).toBeInTheDocument();
        // Sin comprobar no se especula con la causa.
        expect(screen.queryByText(/no distingue la causa/)).not.toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    // Historial sin ruido: resumen en una línea y estado actual desde
    // cuándo, sin la lista degradado/caído/degradado de los parpadeos.
    it('historial: resumen y estado actual, sin lista de transiciones', async () => {
        const components = { ...ALL_OK, llm: 'degraded' as const };
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components }),
        ));
        const { container } = render(
            <ServiceStatus
                initialStatus="degraded"
                initialComponents={components}
                initialHistory={{
                    since: '2026-12-15T06:00:00.000Z',
                    checkedAt: '2026-12-15T08:19:00.000Z',
                    checks: 250,
                    okChecks: 40,
                    degradedChecks: 98,
                    downChecks: 2,
                    splitChecks: 100,
                    splitSince: '2026-12-15T07:00:00.000Z',
                    persistent: true,
                    transitions: [
                        { status: 'degraded', at: '2026-12-15T07:30:00.000Z' },
                        { status: 'down', at: '2026-12-15T07:29:00.000Z' },
                        { status: 'degraded', at: '2026-12-15T07:00:00.000Z' },
                    ],
                }}
            />,
        );
        // Cuotas excluyentes sobre la ventana del desglose (100 desde las
        // 08:00 CET), no sobre las 250 desde las 07:00: antes salía el
        // «98 % sin caída y 98 % con limitaciones» que parecía un error.
        expect(screen.getByText(/En las 100 comprobaciones con desglose desde el .*08:00 CET \(hora de Madrid\): 0\s% operativas \(0\), 98\s% con limitaciones \(98\) y 2\s% caídas \(2\)\./)).toBeInTheDocument();
        expect(screen.getByText(/Degradado desde el .*08:30 CET \(hora de Madrid\)/)).toBeInTheDocument();
        expect(screen.queryByText(/Caído desde/)).not.toBeInTheDocument();
        // Solo la fila del componente afectado, ninguna del historial.
        expect(container.querySelectorAll('li')).toHaveLength(1);
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('historial sin comprobaciones: título y explicación, sin lista vacía', async () => {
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
        expect(screen.getByText(/Registro desde el último despliegue/)).toBeInTheDocument();
        expect(container.querySelectorAll('ul')).toHaveLength(0);
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });
});
