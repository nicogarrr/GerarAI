import { describe, expect, it } from 'vitest';

import { ageAmount, classifyDataAge, parseProvenance } from '@/lib/ui/data-age';

const NOW = new Date('2026-12-14T12:00:00Z');
const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

describe('parseProvenance', () => {
  it('normaliza las etiquetas del motor sin disfrazar lo desconocido de oficial', () => {
    expect(parseProvenance('OFICIAL')).toBe('official');
    expect(parseProvenance('INFERIDO')).toBe('inferred');
    expect(parseProvenance('SIN_DATOS')).toBe('no-data');
    expect(parseProvenance('official')).toBe('official');
    expect(parseProvenance('no-data')).toBe('no-data');
    expect(parseProvenance('')).toBe('unknown');
    expect(parseProvenance(null)).toBe('unknown');
    expect(parseProvenance('cualquiera')).toBe('unknown');
  });
});

describe('classifyDataAge', () => {
  it('sin fecha válida no inventa antigüedad', () => {
    expect(classifyDataAge(null, NOW)).toEqual({ state: 'unknown' });
    expect(classifyDataAge('', NOW)).toEqual({ state: 'unknown' });
    expect(classifyDataAge('no-es-fecha', NOW)).toEqual({ state: 'unknown' });
  });

  it('una fecha futura se declara futura, nunca recién actualizada', () => {
    const age = classifyDataAge(new Date(NOW.getTime() + HOUR), NOW);
    expect(age.state).toBe('future');
  });

  it('fresco dentro del umbral y viejo desde el umbral inclusive', () => {
    expect(classifyDataAge(new Date(NOW.getTime() - DAY + 1), NOW, DAY).state).toBe('fresh');
    expect(classifyDataAge(new Date(NOW.getTime() - DAY), NOW, DAY).state).toBe('stale');
    expect(classifyDataAge(new Date(NOW.getTime() - 30 * DAY), NOW, DAY).state).toBe('stale');
  });

  it('umbral Infinity: la edad se muestra pero nunca caduca por sí sola', () => {
    const age = classifyDataAge('2020-01-01T00:00:00Z', NOW, Number.POSITIVE_INFINITY);
    expect(age.state).toBe('fresh');
  });

  it('umbral inválido cae al defecto de un día', () => {
    expect(classifyDataAge(new Date(NOW.getTime() - 2 * DAY), NOW, 0).state).toBe('stale');
    expect(classifyDataAge(new Date(NOW.getTime() - HOUR), NOW, Number.NaN).state).toBe('fresh');
  });
});

describe('ageAmount', () => {
  it('elige la unidad mayor sin decimales', () => {
    expect(ageAmount(30_000)).toEqual({ value: 0, unit: 'minute' });
    expect(ageAmount(5 * 60_000)).toEqual({ value: 5, unit: 'minute' });
    expect(ageAmount(3 * HOUR)).toEqual({ value: 3, unit: 'hour' });
    expect(ageAmount(11 * DAY)).toEqual({ value: 11, unit: 'day' });
    expect(ageAmount(90 * DAY)).toEqual({ value: 3, unit: 'month' });
    expect(ageAmount(800 * DAY)).toEqual({ value: 2, unit: 'year' });
  });
});
