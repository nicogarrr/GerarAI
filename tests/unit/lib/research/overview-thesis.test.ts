import { describe, expect, it } from 'vitest';

import { resolveOverviewThesis, type OverviewThesisLike } from '@/lib/research/overview-thesis';

const snapshotThesis: OverviewThesisLike = {
  id: 500,
  version: 36,
  status: 'draft',
  created_at: '2026-12-11T10:00:00Z',
  executive_summary: 'Resumen de la tesis.',
  rating: 'buy',
};

const workspaceThesis: OverviewThesisLike = {
  id: 500,
  version: 36,
  status: 'draft',
  created_at: '2026-12-11T10:00:00Z',
  executive_summary: 'Resumen de la tesis.',
  rating: 'buy',
};

describe('resolveOverviewThesis', () => {
  it('usa el snapshot cuando coincide en identidad y estado con el workspace (conserva decision_valuation)', () => {
    const resolved = resolveOverviewThesis(snapshotThesis, {
      thesis: workspaceThesis,
      latestUpdatedAt: '2026-12-11T17:52:00Z',
    });
    expect(resolved).toEqual({
      state: 'ok',
      thesis: snapshotThesis,
      updatedAt: '2026-12-11T17:52:00Z',
      fromWorkspace: false,
    });
  });

  it('usa la tesis del workspace cuando el snapshot anuncia otra versión (tesis fantasma)', () => {
    const resolved = resolveOverviewThesis(
      { ...snapshotThesis, version: 14 },
      { thesis: workspaceThesis, latestUpdatedAt: '2026-12-11T17:52:00Z' },
    );
    expect(resolved).toEqual({
      state: 'ok',
      thesis: workspaceThesis,
      updatedAt: '2026-12-11T17:52:00Z',
      fromWorkspace: true,
    });
  });

  it.each([
    { id: 501, status: 'published', shared: true },
    { id: 502, status: 'draft', shared: false },
    { id: 500, status: 'published', shared: false },
    { id: 500, status: 'draft', shared: true },
  ])('usa la versión del workspace si el mismo número señala otra tesis o estado: %j', (other) => {
    const ownDraft = { ...workspaceThesis, id: 500, shared: false };
    const resolved = resolveOverviewThesis(
      { ...snapshotThesis, ...other },
      { thesis: ownDraft, latestUpdatedAt: null },
    );
    expect(resolved).toMatchObject({ state: 'ok', thesis: ownDraft, fromWorkspace: true });
  });

  it('no anuncia tesis cuando el workspace dice que no hay, aunque el snapshot traiga una', () => {
    expect(
      resolveOverviewThesis(snapshotThesis, { thesis: null, latestUpdatedAt: null }),
    ).toEqual({ state: 'none' });
  });

  it('distingue la lectura fallida del vacío real', () => {
    expect(resolveOverviewThesis(snapshotThesis, null)).toEqual({ state: 'unknown' });
    expect(resolveOverviewThesis(null, null)).toEqual({ state: 'unknown' });
  });

  it('usa created_at cuando el historial no trae fecha', () => {
    const resolved = resolveOverviewThesis(null, {
      thesis: workspaceThesis,
      latestUpdatedAt: null,
    });
    expect(resolved).toEqual({
      state: 'ok',
      thesis: workspaceThesis,
      updatedAt: '2026-12-11T10:00:00Z',
      fromWorkspace: true,
    });
  });

  it('una versión imposible es lectura rota, no tesis v0 en la ficha', () => {
    for (const version of [0, -3, 1.5, Number.NaN]) {
      expect(resolveOverviewThesis(null, {
        thesis: { ...workspaceThesis, version }, latestUpdatedAt: null,
      })).toEqual({ state: 'unknown' });
    }
  });

  it('una fecha futura o imposible no se enseña; cae a created_at válida', () => {
    const now = new Date('2026-12-15T12:00:00Z');
    const resolved = resolveOverviewThesis(null, {
      thesis: workspaceThesis, latestUpdatedAt: '9999-01-01T00:00:00Z',
    }, now);
    expect(resolved).toMatchObject({ state: 'ok', updatedAt: '2026-12-11T10:00:00Z' });
    const noDate = resolveOverviewThesis(null, {
      thesis: { ...workspaceThesis, created_at: 'ayer' }, latestUpdatedAt: 'no-es-fecha',
    }, now);
    expect(noDate).toMatchObject({ state: 'ok', updatedAt: null });
  });
});
