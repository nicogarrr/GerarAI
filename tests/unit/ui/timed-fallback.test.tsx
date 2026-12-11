import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// A11 (vivo): los esqueletos sin plazo se quedaban en «Cargando…» sin
// error ni reintento. TimedFallback es el patrón genérico (15 s por
// defecto): esqueleto dentro del plazo, estado de error declarado con
// reintento pasado el plazo.
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: vi.fn() }),
}));

import { TimedFallback } from '@/components/ui/degraded-state';

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

function renderFallback(timeoutMs = 1000) {
  return render(
    <TimedFallback
      description="La lectura tardó demasiado. Reintenta en unos segundos."
      retryLabel="Reintentar"
      skeleton={<div>Cargando contenido…</div>}
      timeoutMs={timeoutMs}
      title="No se pudo cargar a tiempo"
    />,
  );
}

describe('TimedFallback: esqueleto con plazo', () => {
  it('muestra el esqueleto dentro del plazo', () => {
    renderFallback();
    expect(screen.getByText('Cargando contenido…')).toBeInTheDocument();
    expect(screen.queryByText('No se pudo cargar a tiempo')).not.toBeInTheDocument();
  });

  it('pasado el plazo declara el error con reintento y hora', () => {
    renderFallback();
    act(() => {
      vi.advanceTimersByTime(999);
    });
    expect(screen.getByText('Cargando contenido…')).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.queryByText('Cargando contenido…')).not.toBeInTheDocument();
    expect(screen.getByText('No se pudo cargar a tiempo')).toBeInTheDocument();
    expect(screen.getByText('La lectura tardó demasiado. Reintenta en unos segundos.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
    expect(screen.getByText(/Fallo detectado a las/)).toBeInTheDocument();
  });
});
