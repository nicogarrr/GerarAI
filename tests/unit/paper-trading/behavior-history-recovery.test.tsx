import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getBehaviorPatterns: vi.fn(), getSimVsReal: vi.fn() }));
vi.mock('@/lib/actions/strategy-lab.actions', () => api);
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));

import { BehaviorSimPanel } from '@/components/paper-trading/BehaviorSimPanel';

beforeEach(() => {
    vi.resetAllMocks();
    api.getBehaviorPatterns.mockResolvedValue({ patterns: [{ pattern: 'Patrón confirmado', status: 'observado' }] });
    api.getSimVsReal.mockResolvedValue({ cohorts: [{ cohort_label: 'Ejemplo', paired_ops: 0, simulated_ops: 0, real_ops: 3 }] });
});

describe('muestra demo para simuladas frente a reales', () => {
    it('no envía historial simulado desconocido como cero, y conserva los patrones reales', async () => {
        // Unknown is intentionally distinct from an empty successful history result.
        render(await BehaviorSimPanel({ demoRows: null }));
        expect(api.getSimVsReal).not.toHaveBeenCalled();
        expect(screen.getByText('Patrón confirmado')).toBeInTheDocument();
        expect(screen.getByText(/no ha podido completar la consulta/i)).toBeInTheDocument();
        expect(screen.queryByTestId('sim-vs-real-cohorts')).not.toBeInTheDocument();
    });

    it('sí compara un historial vacío cuando la lectura terminó correctamente', async () => {
        render(await BehaviorSimPanel({ demoRows: [] }));
        expect(api.getSimVsReal).toHaveBeenCalledExactlyOnceWith([]);
        expect(screen.getByText(/0 emparejadas de 0 simuladas frente a 3 reales/)).toBeInTheDocument();
        expect(screen.queryByText(/no ha podido completar la consulta/i)).not.toBeInTheDocument();
    });
});
