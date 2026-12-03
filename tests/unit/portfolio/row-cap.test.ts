import { describe, expect, it } from 'vitest';

import { PORTFOLIO_ROWS_CAP, capRowsByMagnitude } from '@/lib/portfolio/row-cap';

const rows = (vals: Array<number | null | undefined>) => vals.map((v, i) => ({ id: i, v }));
const ids = (r: { id: number }[]) => r.map((x) => x.id);

describe('capRowsByMagnitude', () => {
  it('el tope es 50', () => expect(PORTFOLIO_ROWS_CAP).toBe(50));

  it('con cap o menos filas, o expandido, devuelve todo en orden de llegada', () => {
    const r = rows([3, 1, 2]);
    expect(capRowsByMagnitude(r, (x) => x.v, false, 3)).toMatchObject({ capped: false, total: 3 });
    expect(ids(capRowsByMagnitude(r, (x) => x.v, false, 3).rows)).toEqual([0, 1, 2]);
    const big = rows([1, 9, 2, 8]);
    const full = capRowsByMagnitude(big, (x) => x.v, true, 2);
    expect(full.capped).toBe(false);
    expect(ids(full.rows)).toEqual([0, 1, 2, 3]);
  });

  it('acotado: mayor magnitud primero (valor absoluto), grandes al final del input entran, negativo grande entra', () => {
    const r = capRowsByMagnitude(rows([1, 2, 3, 50, -90, 70]), (x) => x.v, false, 3);
    expect(r.capped).toBe(true);
    expect(r.total).toBe(6);
    expect(ids(r.rows)).toEqual([4, 5, 3]);
  });

  it('sin dato cae por debajo de un cero real aunque se declare ANTES; empates en orden de llegada', () => {
    const r = capRowsByMagnitude(rows([null, 0, undefined, 0, Number.NaN]), (x) => x.v, false, 2);
    expect(ids(r.rows)).toEqual([1, 3]);
    const t = capRowsByMagnitude(rows([7, 7, 7, 9]), (x) => x.v, false, 3);
    expect(ids(t.rows)).toEqual([3, 0, 1]);
  });

  it('no muta la entrada', () => {
    const r = rows([1, 5, 3]);
    capRowsByMagnitude(r, (x) => x.v, false, 2);
    expect(ids(r)).toEqual([0, 1, 2]);
  });
});
