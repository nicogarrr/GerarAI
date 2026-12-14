import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ServiceStatus from '@/components/support/ServiceStatus';
import type { ServiceComponents } from '@/lib/system/backend-status-probe';

const ALL_OK: ServiceComponents = {
    web: 'ok',
    engine: 'ok',
    database: 'ok',
    schema: 'ok',
    scheduler: 'unknown',
    redis: 'ok',
    search: 'ok',
    storage: 'ok',
    pool: 'ok',
    queues: 'ok',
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
});
