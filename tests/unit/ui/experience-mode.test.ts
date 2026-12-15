import { describe, expect, it } from 'vitest';

import {
  DEFAULT_EXPERIENCE_MODE,
  EXPERIENCE_MODES,
  isExperienceMode,
  parseExperienceMode,
} from '@/lib/ui/experience-mode';

describe('parseExperienceMode', () => {
  it('respeta los tres perfiles y la cookie histórica avanzada', () => {
    expect(parseExperienceMode('principiante')).toBe('principiante');
    expect(parseExperienceMode('intermedio')).toBe('intermedio');
    expect(parseExperienceMode('experto')).toBe('experto');
    // Quien ya tenía «avanzado» no pierde detalle: se lee como experto.
    expect(parseExperienceMode('avanzado')).toBe('experto');
    expect(EXPERIENCE_MODES).toEqual(['principiante', 'intermedio', 'experto']);
  });

  it('sin cookie o con valor corrupto cae a intermedio (densidad media)', () => {
    expect(DEFAULT_EXPERIENCE_MODE).toBe('intermedio');
    expect(parseExperienceMode(null)).toBe('intermedio');
    expect(parseExperienceMode(undefined)).toBe('intermedio');
    expect(parseExperienceMode('')).toBe('intermedio');
    expect(parseExperienceMode('PRINCIPIANTE')).toBe('intermedio');
  });

  it('isExperienceMode solo acepta los tres valores exactos', () => {
    expect(isExperienceMode('principiante')).toBe(true);
    expect(isExperienceMode('intermedio')).toBe(true);
    expect(isExperienceMode('experto')).toBe(true);
    expect(isExperienceMode('avanzado')).toBe(false);
    expect(isExperienceMode('beginner')).toBe(false);
    expect(isExperienceMode(null)).toBe(false);
    expect(isExperienceMode(1)).toBe(false);
  });
});
