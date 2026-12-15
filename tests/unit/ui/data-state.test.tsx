import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { DataState, ProvenanceLine } from '@/components/ui/data-state';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

const NOW = new Date('2026-12-14T12:00:00Z');

function renderInMode(mode: ExperienceMode, ui: React.ReactNode) {
  return render(<ExperienceModeProvider mode={mode}>{ui}</ExperienceModeProvider>);
}

describe('DataState: carga, error, vacío y dato viejo no se confunden', () => {
  it('cargando anuncia estado accesible y, en principiante, explica la espera', () => {
    renderInMode('principiante', <DataState kind="loading" />);
    expect(screen.getByRole('status')).toHaveTextContent('Cargando datos');
    expect(screen.getByText(/Estamos trayendo los datos/)).toBeInTheDocument();
  });

  it('error dice que la lectura falló (no «sin datos») y ofrece reintento', () => {
    const onRetry = vi.fn();
    renderInMode('avanzado', <DataState kind="error" onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('No se pudieron cargar los datos');
    expect(screen.getByText(/no significa que no haya datos/)).toBeInTheDocument();
    screen.getByRole('button', { name: /Reintentar/ }).click();
    expect(onRetry).toHaveBeenCalledTimes(1);
    // En experto no se repite la explicación básica.
    expect(screen.queryByText(/Un error de carga no es lo mismo/)).not.toBeInTheDocument();
  });

  it('vacío en principiante aclara que no es un fallo', () => {
    renderInMode('principiante', <DataState kind="empty" title="Sin alertas" />);
    expect(screen.getByText('Sin alertas')).toBeInTheDocument();
    expect(screen.getByText(/está vacío de verdad, no es un fallo/)).toBeInTheDocument();
  });

  it('dato viejo avisa encima del dato, con procedencia, antigüedad y reintento', () => {
    renderInMode(
      'avanzado',
      <DataState
        kind="stale"
        onRetry={() => {}}
        provenance={{
          asOf: '2026-12-03T12:00:00Z',
          now: NOW,
          provenance: 'OFICIAL',
          source: 'SEC',
          staleAfterMs: 24 * 60 * 60 * 1000,
        }}
      />,
    );
    expect(screen.getByText('Estás viendo datos guardados')).toBeInTheDocument();
    expect(screen.getByText('OFICIAL')).toBeInTheDocument();
    expect(screen.getByText(/Fuente: SEC/)).toBeInTheDocument();
    expect(screen.getByText(/hace 11 días/)).toBeInTheDocument();
    expect(screen.getByText('Dato antiguo')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reintentar/ })).toBeInTheDocument();
  });
});

describe('ProvenanceLine', () => {
  it('sin fecha ni fuente lo declara, no lo omite ni lo inventa', () => {
    renderInMode('avanzado', <ProvenanceLine provenance="SIN_DATOS" />);
    expect(screen.getByText('SIN DATOS')).toBeInTheDocument();
    expect(screen.getByText('Fuente no declarada')).toBeInTheDocument();
    expect(screen.getByText('fecha no consta')).toBeInTheDocument();
  });

  it('una fecha futura se declara como tal', () => {
    renderInMode(
      'avanzado',
      <ProvenanceLine asOf="2027-01-01T00:00:00Z" now={NOW} source="Proveedor" />,
    );
    expect(screen.getByText(/fecha futura/)).toBeInTheDocument();
  });

  it('en principiante explica la etiqueta; en experto no', () => {
    const { unmount } = renderInMode(
      'principiante',
      <ProvenanceLine asOf="2026-12-14T11:00:00Z" explain now={NOW} provenance="INFERIDO" source="Cálculo propio" />,
    );
    expect(screen.getByText('INFERIDO')).toBeInTheDocument();
    expect(screen.getByText(/hace 1 hora/)).toBeInTheDocument();
    expect(screen.getByText(/La etiqueta dice de dónde sale el dato/)).toBeInTheDocument();
    unmount();
    renderInMode(
      'avanzado',
      <ProvenanceLine asOf="2026-12-14T11:00:00Z" explain now={NOW} provenance="INFERIDO" source="Cálculo propio" />,
    );
    expect(screen.queryByText(/La etiqueta dice de dónde sale el dato/)).not.toBeInTheDocument();
  });

  it('uses the explicit route locale for the heading and nested provenance', () => {
    renderInMode('avanzado', <DataState kind="stale" locale="en" provenance={{ provenance: 'OFICIAL' }} />);
    expect(screen.getByText('OFFICIAL')).toBeInTheDocument();
    expect(screen.queryByText('OFICIAL')).not.toBeInTheDocument();
  });

  it('solo enlaza fuentes https', () => {
    renderInMode(
      'avanzado',
      <ProvenanceLine asOf="2026-12-14T11:00:00Z" href="http://example.com" now={NOW} source="X" />,
    );
    expect(screen.queryByRole('link', { name: 'Ver fuente' })).not.toBeInTheDocument();
  });
});
