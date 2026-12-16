import { describe, expect, it } from 'vitest';

import {
  DEFAULT_EXPERIENCE_MODE,
  EXPERIENCE_MODES,
  experienceRank,
  hasExperienceModeChoice,
  isExperienceMode,
  parseExperienceMode,
  parseExperienceModeChoice,
  plainDescriptionKey,
  plainLabelKey,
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

describe('lenguaje llano por nivel en la navegación', () => {
  it('en Simple la jerga se llama por lo que hace', () => {
    expect(plainLabelKey('nav.items.watchlist', 'principiante')).toBe('nav.itemsPlain.watchlist');
    expect(plainLabelKey('nav.items.insider', 'principiante')).toBe('nav.itemsPlain.insider');
    expect(plainLabelKey('nav.items.ownership', 'principiante')).toBe('nav.itemsPlain.ownership');
    expect(plainLabelKey('nav.items.oportunidadesDca', 'principiante')).toBe('nav.itemsPlain.oportunidadesDca');
    expect(plainLabelKey('nav.items.propicks', 'principiante')).toBe('nav.itemsPlain.propicks');
    expect(plainLabelKey('nav.items.whatIf', 'principiante')).toBe('nav.itemsPlain.whatIf');
    expect(plainDescriptionKey('nav.descriptions.ownership', 'principiante')).toBe('nav.descriptionsPlain.ownership');
    // Nombres que no dicen qué hay dentro: también se llaman por lo que hacen.
    expect(plainLabelKey('nav.items.inteligencia', 'principiante')).toBe('nav.itemsPlain.inteligencia');
    expect(plainLabelKey('nav.items.laboratorio', 'principiante')).toBe('nav.itemsPlain.laboratorio');
    expect(plainLabelKey('nav.items.cuellos', 'principiante')).toBe('nav.itemsPlain.cuellos');
    expect(plainLabelKey('nav.items.resumenes', 'principiante')).toBe('nav.itemsPlain.resumenes');
    expect(plainLabelKey('nav.items.export', 'principiante')).toBe('nav.itemsPlain.export');
    // Toda descripción de destino tiene versión llana en Simple.
    for (const key of ['hoy', 'resumenes', 'panoramaMercado', 'cuellos', 'cripto', 'comparador'] as const) {
      expect(plainDescriptionKey(`nav.descriptions.${key}`, 'principiante')).toBe(`nav.descriptionsPlain.${key}`);
    }
  });

  it('Intermedio y Experto conservan el nombre técnico', () => {
    for (const mode of ['intermedio', 'avanzado'] as const) {
      expect(plainLabelKey('nav.items.watchlist', mode)).toBe('nav.items.watchlist');
      expect(plainLabelKey('nav.items.ownership', mode)).toBe('nav.items.ownership');
      expect(plainLabelKey('nav.items.inteligencia', mode)).toBe('nav.items.inteligencia');
      expect(plainLabelKey('nav.items.cuellos', mode)).toBe('nav.items.cuellos');
      expect(plainDescriptionKey('nav.descriptions.ownership', mode)).toBe('nav.descriptions.ownership');
      expect(plainDescriptionKey('nav.descriptions.hoy', mode)).toBe('nav.descriptions.hoy');
    }
  });

  it('las etiquetas ya llanas no cambian en ningún nivel', () => {
    for (const mode of EXPERIENCE_MODES) {
      expect(plainLabelKey('nav.items.inicio', mode)).toBe('nav.items.inicio');
      expect(plainLabelKey('nav.portfolio', mode)).toBe('nav.portfolio');
    }
  });
});
