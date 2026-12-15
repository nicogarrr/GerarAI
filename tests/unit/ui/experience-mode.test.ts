import { describe, expect, it } from 'vitest';

import {
  DEFAULT_EXPERIENCE_MODE,
  EXPERIENCE_MODES,
  experienceRank,
  hasExperienceModeChoice,
  isExperienceMode,
  parseExperienceMode,
  parseExperienceModeChoice,
  resolveExperienceMode,
} from '@/lib/ui/experience-mode';

describe('parseExperienceMode', () => {
  it('respeta los tres niveles guardados (Simple/Intermedio/Experto)', () => {
    expect(parseExperienceMode('principiante')).toBe('principiante');
    expect(parseExperienceMode('intermedio')).toBe('intermedio');
    expect(parseExperienceMode('avanzado')).toBe('avanzado');
    expect(EXPERIENCE_MODES).toEqual(['principiante', 'intermedio', 'avanzado']);
    expect(experienceRank('principiante')).toBe(0);
    expect(experienceRank('intermedio')).toBe(1);
    expect(experienceRank('avanzado')).toBe(2);
  });

  it('acepta los alias visibles: simple = principiante, experto = avanzado', () => {
    expect(parseExperienceMode('simple')).toBe('principiante');
    expect(parseExperienceMode('experto')).toBe('avanzado');
    expect(parseExperienceModeChoice('simple')).toBe('principiante');
    expect(parseExperienceModeChoice('experto')).toBe('avanzado');
  });

  it('sin elección o con valor corrupto cae a Simple, el defecto marcado', () => {
    expect(DEFAULT_EXPERIENCE_MODE).toBe('principiante');
    expect(parseExperienceMode(null)).toBe('principiante');
    expect(parseExperienceMode(undefined)).toBe('principiante');
    expect(parseExperienceMode('')).toBe('principiante');
    expect(parseExperienceMode('PRINCIPIANTE')).toBe('principiante');
    expect(parseExperienceMode('beginner')).toBe('principiante');
  });

  it('isExperienceMode solo acepta los tres valores guardados exactos', () => {
    expect(isExperienceMode('principiante')).toBe(true);
    expect(isExperienceMode('intermedio')).toBe(true);
    expect(isExperienceMode('avanzado')).toBe(true);
    expect(isExperienceMode('simple')).toBe(false);
    expect(isExperienceMode('experto')).toBe(false);
    expect(isExperienceMode(null)).toBe(false);
    expect(isExperienceMode(1)).toBe(false);
  });
});

describe('elección guardada y precedencia cuenta > cookie', () => {
  it('sin elección válida no hay elección: el onboarding debe ofrecerla', () => {
    expect(parseExperienceModeChoice(null)).toBeNull();
    expect(parseExperienceModeChoice(undefined)).toBeNull();
    expect(parseExperienceModeChoice('')).toBeNull();
    expect(parseExperienceModeChoice('corrupto')).toBeNull();
    expect(hasExperienceModeChoice(null, null)).toBe(false);
    expect(hasExperienceModeChoice(undefined, 'corrupto')).toBe(false);
  });

  it('manda la cuenta; la cookie es el respaldo de este navegador', () => {
    expect(resolveExperienceMode('principiante', 'avanzado')).toBe('principiante');
    expect(resolveExperienceMode('experto', 'principiante')).toBe('avanzado');
    expect(resolveExperienceMode(null, 'intermedio')).toBe('intermedio');
    expect(resolveExperienceMode('corrupto', 'simple')).toBe('principiante');
    expect(resolveExperienceMode(null, null)).toBe('principiante');
    expect(hasExperienceModeChoice('intermedio', null)).toBe(true);
    expect(hasExperienceModeChoice(null, 'avanzado')).toBe(true);
  });
});
