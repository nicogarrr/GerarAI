import { describe, expect, it } from 'vitest';

import {
  DEFAULT_EXPERIENCE_MODE,
  EXPERIENCE_MODES,
  isExperienceMode,
  experienceRank,
  parseExperienceMode,
} from '@/lib/ui/experience-mode';

describe('parseExperienceMode', () => {
  it('respeta los tres modos válidos', () => {
    expect(parseExperienceMode('principiante')).toBe('principiante');
    expect(parseExperienceMode('intermedio')).toBe('intermedio');
    expect(parseExperienceMode('avanzado')).toBe('avanzado');
    expect(EXPERIENCE_MODES).toEqual(['principiante', 'intermedio', 'avanzado']);
    expect(experienceRank('principiante')).toBe(0);
    expect(experienceRank('intermedio')).toBe(1);
    expect(experienceRank('avanzado')).toBe(2);
  });

  it('sin cookie o con valor corrupto cae al modo histórico, sin perder detalle', () => {
    expect(DEFAULT_EXPERIENCE_MODE).toBe('avanzado');
    expect(parseExperienceMode(null)).toBe('avanzado');
    expect(parseExperienceMode(undefined)).toBe('avanzado');
    expect(parseExperienceMode('')).toBe('avanzado');
    expect(parseExperienceMode('experto')).toBe('avanzado'); // alias visible del modo avanzado
    expect(parseExperienceMode('PRINCIPIANTE')).toBe('avanzado');
  });

  it('isExperienceMode solo acepta los tres valores exactos', () => {
    expect(isExperienceMode('principiante')).toBe(true);
    expect(isExperienceMode('intermedio')).toBe(true);
    expect(isExperienceMode('avanzado')).toBe(true);
    expect(isExperienceMode('beginner')).toBe(false);
    expect(isExperienceMode(null)).toBe(false);
    expect(isExperienceMode(1)).toBe(false);
  });
});
