import { act, render, screen, waitFor } from '@testing-library/react';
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
    vi.useRealTimers();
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

    // Un 502 sin contrato no confirma caída: el primer refresco fallido
    // conserva el estado del SSR (antes pintaba un falso «Caído»
    // segundos después del primer pintado bueno, contra la banda
    // global) y solo la segunda lectura sin confirmar, tras el
    // reintento corto, pasa a «sin comprobar» —nunca a «Caído» sin que
    // la sonda lo declare en el cuerpo—.
    it('refresco con 502 sin contrato: conserva el SSR y luego sin comprobar, no Caído', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('fetch', vi.fn(async () =>
            new Response('<html>Bad Gateway</html>', { status: 502 }),
        ));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await act(async () => {});
        expect(fetch).toHaveBeenCalledTimes(1);
        expect(screen.getByText(/Operativo:/)).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(fetch).toHaveBeenCalledTimes(2);
        expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument();
        expect(screen.queryByText(/Caído:/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Operativo:/)).not.toBeInTheDocument();
        expect(screen.getByText(/^Sin comprobar: Página web/)).toBeInTheDocument();
    });

    it('refresco sin red: desconocido tras confirmar, nunca el ok anterior para siempre', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await act(async () => {});
        expect(screen.getByText(/Operativo:/)).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument();
        expect(screen.getByText(/^Sin comprobar:/)).toBeInTheDocument();
    });

    it('la hora del aviso es el since de la sonda, la misma que la banda global', async () => {
        const components = { ...ALL_OK, llm: 'degraded' as const };
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', components, since: '2026-12-17T15:35:00.000Z' }),
        ));
        render(
            <ServiceStatus
                initialStatus="degraded"
                initialComponents={components}
                initialSince="2026-12-17T15:35:00.000Z"
            />,
        );
        // 15:35 UTC = 16:35 CET, ya en el primer pintado del SSR.
        expect(screen.getByText(/Degradado desde el .*16:35 CET \(hora de Madrid\)/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
        expect(screen.getByText(/Degradado desde el .*16:35 CET \(hora de Madrid\)/)).toBeInTheDocument();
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
                    windowDays: 30,
                    windowChecks: 1,
                    windowOkChecks: 1,
                    windowDegradedChecks: 0,
                    windowProviderChecks: 0,
                    windowServiceDegradedChecks: 0,
                    windowUnclassifiedDegradedChecks: 0,
                    windowDownChecks: 0,
                    persistent,
                    transitions: [{ status: 'ok', at: '2026-12-14T16:31:39.000Z' }],
                }}
            />,
        );
        expect(screen.getByText(/Última comprobación:.*17:31 CET \(hora de Madrid\)/)).toBeInTheDocument();
        const memory = /Registro desde el último despliegue/;
        const saved = /Registro guardado entre despliegues/;
        // Recuento sin porcentaje: 1 comprobación confirmada se dice tal cual.
        expect(screen.getByText(/Últimos 30 días, 1 comprobaciones confirmadas: 1 sin limitaciones, 0 solo con limitación de proveedor externo, 0 con limitaciones del servicio y 0 caídas\./)).toBeInTheDocument();
        expect(screen.queryByText(/%/)).not.toBeInTheDocument();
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
                    windowDays: 30,
                    windowChecks: 100,
                    windowOkChecks: 0,
                    windowDegradedChecks: 98,
                    windowProviderChecks: 90,
                    windowServiceDegradedChecks: 5,
                    windowUnclassifiedDegradedChecks: 3,
                    windowDownChecks: 2,
                    persistent: true,
                    transitions: [
                        { status: 'degraded', at: '2026-12-15T07:30:00.000Z' },
                        { status: 'down', at: '2026-12-15T07:29:00.000Z' },
                        { status: 'degraded', at: '2026-12-15T07:00:00.000Z' },
                    ],
                }}
            />,
        );
        // Recuento sobre la ventana móvil de 30 días (100
        // comprobaciones), no sobre las 250 acumuladas, sin porcentaje
        // y con el degradado separado en proveedor/servicio/sin clasificar.
        expect(screen.getByText(/Últimos 30 días, 100 comprobaciones confirmadas: 0 sin limitaciones, 90 solo con limitación de proveedor externo, 5 con limitaciones del servicio y 2 caídas\./)).toBeInTheDocument();
        expect(screen.getByText(/3 comprobaciones con limitaciones anteriores a esta separación no se reparten/)).toBeInTheDocument();
        expect(screen.queryByText(/\d\s% (operativas|con limitaciones|caídas)/)).not.toBeInTheDocument();
        expect(screen.getByText(/no un porcentaje del tiempo ni un compromiso de disponibilidad/)).toBeInTheDocument();
        expect(screen.getByText(/Degradado desde el .*08:30 CET \(hora de Madrid\)/)).toBeInTheDocument();
        expect(screen.queryByText(/Caído desde/)).not.toBeInTheDocument();
        // Solo la fila del componente afectado, ninguna del historial.
        expect(container.querySelectorAll('li')).toHaveLength(1);
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('historial con datos: contexto visible de las comprobaciones y de «limitaciones» (QA 2026-12-16)', async () => {
        // El recuento del historial salía sin contexto (la explicación
        // vivía tras la (i)): qué cuenta una comprobación y qué significa
        // «con limitaciones» se leen ahora en la propia sección.
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components: ALL_OK }),
        ));
        render(
            <ServiceStatus
                initialStatus="ok"
                initialComponents={ALL_OK}
                initialHistory={{
                    since: '2026-12-15T06:00:00.000Z',
                    checkedAt: '2026-12-15T08:19:00.000Z',
                    checks: 100,
                    okChecks: 60,
                    windowDays: 30,
                    windowChecks: 100,
                    windowOkChecks: 60,
                    windowDegradedChecks: 38,
                    windowProviderChecks: 30,
                    windowServiceDegradedChecks: 8,
                    windowUnclassifiedDegradedChecks: 0,
                    windowDownChecks: 2,
                    persistent: true,
                    transitions: [],
                }}
            />,
        );
        expect(screen.getByText(/Una pasada confirmada de la sonda sobre los 16 componentes/)).toBeInTheDocument();
        expect(screen.getByText(/El recuento es de pasadas, no de tiempo/)).toBeInTheDocument();
        expect(screen.getByText(/«Solo proveedor externo» es cuota de IA agotada/)).toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    // Cuota IA sola: se nombra como limitación de proveedor externo
    // con el resto operativo, sin el «no distingue la causa».
    it('limitación solo de proveedor se explica como tal, no como caída del servicio', async () => {
        const components = { ...ALL_OK, llm: 'degraded' as const };
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'degraded', impact: 'provider', components }),
        ));
        render(<ServiceStatus initialStatus="degraded" initialImpact="provider" initialComponents={components} />);
        expect(screen.getByText('Funcionando con limitaciones')).toBeInTheDocument();
        expect(screen.getByText(/limitación de proveedor externo.*el resto del servicio consta operativo/)).toBeInTheDocument();
        expect(screen.queryByText(/no distingue la causa/)).not.toBeInTheDocument();
        await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    });

    it('avisos de estado: la respuesta va visible, no escondida tras la (i) (QA 2026-12-16)', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            Response.json({ status: 'ok', components: ALL_OK }),
        ));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        expect(screen.getByText('Avisos de estado')).toBeInTheDocument();
        expect(screen.getByText(/No hay suscripción automática a avisos de estado/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Ir a Ayuda y contacto' })).toBeInTheDocument();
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
                    windowDays: 30,
                    windowChecks: 0,
                    windowOkChecks: 0,
                    windowDegradedChecks: 0,
                    windowProviderChecks: 0,
                    windowServiceDegradedChecks: 0,
                    windowUnclassifiedDegradedChecks: 0,
                    windowDownChecks: 0,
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

    // 2026-12-18: readiness ready 12/12 y /estado seguía «Caído» porque
    // solo cargaba al montar. Con la cadencia de la banda (60 s) la
    // recuperación se pinta sin recargar.
    it('refresca cada 60 s: la recuperación retira el Caído sin recargar', async () => {
        vi.useFakeTimers();
        const downComponents = { ...ALL_OK, engine: 'down' as const, database: 'down' as const };
        vi.stubGlobal('fetch', vi.fn()
            .mockResolvedValueOnce(Response.json(
                { status: 'down', components: downComponents, since: '2026-12-18T01:06:03.000Z' },
                { status: 503 },
            ))
            .mockResolvedValueOnce(Response.json({ status: 'ok', components: ALL_OK })));
        render(<ServiceStatus initialStatus="down" initialComponents={downComponents} initialSince="2026-12-18T01:06:03.000Z" />);
        await act(async () => {});
        expect(fetch).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('status')).toHaveTextContent(/Caído/);
        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(fetch).toHaveBeenCalledTimes(2);
        expect(screen.getByRole('status')).toHaveTextContent(/Operativo/);
    });

    // Sin timeout, un fetch colgado dejaba el SSR sin refrescar para
    // siempre. A los 8 s aborta, cuenta como sin confirmar y el
    // reintento corto confirma «sin comprobar» (nunca Caído inventado).
    it('fetch colgado: aborta a los 8 s y confirma sin comprobar tras el reintento', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
        })));
        render(<ServiceStatus initialStatus="ok" initialComponents={ALL_OK} />);
        await act(async () => {});
        expect(fetch).toHaveBeenCalledTimes(1);
        expect(screen.getByText(/Operativo:/)).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        // Primer desconocido: se conserva el SSR y va el reintento corto.
        expect(screen.getByText(/Operativo:/)).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(fetch).toHaveBeenCalledTimes(2);
        await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
        expect(screen.getByText(/No se pudo comprobar el estado/)).toBeInTheDocument();
    });
});
